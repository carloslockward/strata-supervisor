"""Control of `strata launch`: load, unload, state and the stop on SIGTERM.

Rules from IMPLEMENTATION.md, section 5:
- The model state comes only from `strata runtime status --profile launch-<name> --output json`.
  Only `stopped` counts as unloaded. A PID says nothing, because the server runs in its own session.
- `strata launch --stop` always exits 0, so its result is checked through the status.
- Cancelling a download or load: SIGINT, wait, SIGTERM, then `launch --stop`. The signals go to the
  launch's whole process group: the launch runs setup.py as a child for the download and does not
  end it on SIGINT (runner.py, run(), v0.2.9). The server is not hit, it has its own session.
- The container stop by Unraid kills after DOCKER_TIMEOUT (10 s), so shutdown() keeps a fixed budget.
- Processes start with argument lists only, never through a shell.

Model names are chosen by the UI and must already be valid Strata slugs, so the profile name is
always `launch-<name>` and never a guess (an unknown profile also reports `stopped`).
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol

from ..core.commands import run_command
from .state_fixes import forget_hardware

# Same character rules as slug() in strata_cli/launch/settings.py (v0.2.9), which keeps such names unchanged.
MODEL_NAME = re.compile(r"[a-z][a-z0-9_]*(?:-[a-z0-9_]+)*")
MODEL_NAME_MAX = 48
OUTPUT_LINES = 2000

STATUS_TIMEOUT_S = 30
PLAN_TIMEOUT_S = 180
UNLOAD_STOP_TIMEOUT_S = 200  # `launch --stop` waits up to 180 s per profile itself
UNLOAD_POLL_S = 1.0
# The owner answers no status question while it stops the engine (about 6 s seen on a 35B model; a longer
# shutdown_timeout takes longer). Once it has answered the stop, a status read is immediate, so this only bounds a failed stop.
UNLOAD_SETTLE_S = 60

# Interactive unload: as patient as the official entrypoint.
CANCEL_INT_WAIT_S = 30
CANCEL_TERM_WAIT_S = 5

# Container stop: everything must end well under DOCKER_TIMEOUT (10 s).
SHUTDOWN_BUDGET_S = 8.0
SHUTDOWN_INT_WAIT_S = 3.0
SHUTDOWN_TERM_WAIT_S = 1.5
SHUTDOWN_MIN_STOP_S = 1.0


class LaunchError(Exception):
    """A request the controller refuses, with a message for the UI."""


def check_model_name(name: str) -> str:
    if len(name) > MODEL_NAME_MAX or not MODEL_NAME.fullmatch(name) or "--" in name:
        raise LaunchError(
            f"{name!r} is not a valid model name: use lowercase letters, digits, '-' and '_', "
            f"start with a letter, at most {MODEL_NAME_MAX} characters."
        )
    return name


def failure_message(lines: list[str], exit_code: int, what: str = "strata launch") -> str:
    """What Strata said when `strata launch` or its setup ended with an error: its last line that starts with
    "strata:" (the CLI writes its refusals that way, e.g. "strata: There is no model called 'UD-IQ1_S'.") or "[X]"
    (setup.py's fail()), without that mark. Without such a line, the exit code."""
    for line in reversed(lines):
        text = line.strip()
        for mark in ("strata:", "[X]"):
            if text.startswith(mark) if mark == "[X]" else text.lower().startswith(mark):
                return text[len(mark):].strip()
    return f"{what} ended with exit code {exit_code}; the log says more."


# Strata's setup writes its download and check figures as "\r  <label>: 1.23 / 4.56 GB (27%)" (setup.py
# progress_figures(); the pipe's universal newlines split them into lines).
SETUP_PROGRESS = re.compile(r"^\s*(.+?):\s+([\d.]+)\s*/\s*([\d.]+)\s*GB\b")

# The preset files that carry model_config.preset_extra() (_write_extra()), one for loads, one for plans: both can run at once.
EXTRA_PRESET = "strata-supervisor-extra-settings"
PLAN_PRESET = "strata-supervisor-plan-settings"

SETUP_THEN_LAUNCH = Path(__file__).with_name("setup_then_launch.py")


def setup_progress(lines: list[str]) -> dict | None:
    """The last figures of Strata's setup in these lines, or None."""
    for line in reversed(lines):
        m = SETUP_PROGRESS.match(line)
        if m:
            total = float(m.group(3))
            if total > 0:
                return {"label": m.group(1).strip(), "done": int(float(m.group(2)) * 1e9), "total": int(total * 1e9)}
    return None


def profile_of(name: str) -> str:
    return "launch-" + check_model_name(name)


@dataclass(frozen=True)
class RuntimeStatus:
    """Parsed `strata runtime status`. `state` is "unknown" when the answer could not be read."""

    state: str
    raw: dict
    error: str | None = None

    @property
    def unloaded(self) -> bool:
        return self.state == "stopped"


def parse_runtime_status(stdout: str) -> RuntimeStatus:
    line = next((line for line in stdout.splitlines() if line.strip()), "")
    try:
        data = json.loads(line)
    except ValueError:
        return RuntimeStatus("unknown", {}, f"unreadable status output: {stdout.strip()[:200]!r}")
    if not isinstance(data, dict):
        return RuntimeStatus("unknown", {}, "status output has no state")
    if not isinstance(data.get("state"), str):
        # Strata's failed status (e.g. exit 3 while an unload ends the engine) is {"ok": false, "error": {"code",
        # "message"}} without a state: pass its message on unchanged (IMPLEMENTATION.md, section 7, "Error and info messages")
        error = data.get("error")
        message = error.get("message") if isinstance(error, dict) else error
        return RuntimeStatus("unknown", data, message if isinstance(message, str) and message else "status output has no state")
    return RuntimeStatus(data["state"], data, data.get("error") if isinstance(data.get("error"), str) else None)


Runner = Callable[[list[str], float], tuple[int, str]]


class PortHolder(Protocol):
    """The API-port placeholder, see placeholder.py."""

    held: bool

    def try_hold(self) -> bool: ...
    def hold(self) -> bool: ...
    def release(self) -> None: ...


class _NoPlaceholder:
    held = False

    def try_hold(self) -> bool:
        return False

    def hold(self) -> bool:
        return False

    def release(self) -> None:
        pass


@dataclass
class _Launch:
    name: str
    process: subprocess.Popen
    started: float
    exit_code: int | None = None
    error: str | None = None   # Strata's own message when the launch ended with an error (launch_error)
    what: str = "setup"        # install runs only: "setup", "revision" or "download" (install()), "tier" (tier_update())
    cancelled: bool = False    # install runs only: ended by cancel_install(), so its exit code is no error
    progress: dict | None = None   # tier_update(): Strata's last figures (install_state())
    after: Callable[[], None] | None = None   # install(): run when setup has ended; the run counts as running until then
    settled: bool = False
    explain: Callable[[str], str | None] | None = None   # start(): our words under a line of Strata's (launch_notes.py)
    pick: Callable[[str], str | None] | None = None      # start(): what to keep of a line for the pages (picked)
    picked: list[str] = field(default_factory=list)


class Launcher:
    def __init__(
        self,
        strata_bin: Path,
        *,
        port: int,
        data_dir: Path = Path("/data/Strata-data"),
        api_key: str | None = None,
        env: dict[str, str] | None = None,
        runner: Runner = run_command,
        clock: Callable[[], float] = time.monotonic,
        placeholder: PortHolder | None = None,
        python_bin: Path | None = None,
        setup_py: Path | None = None,
    ) -> None:
        self._strata = str(strata_bin)
        # Strata's setup for install(): beside the Terminal's bin folder (/opt/strata/terminal/setup.py), run with the
        # Terminal's own Python, the way `strata launch` runs it (strata_cli/launch/runner.py).
        terminal = Path(strata_bin).parent.parent
        self._setup_py = Path(setup_py) if setup_py else terminal / "setup.py"
        self._python = Path(python_bin) if python_bin else terminal / "python" / "bin" / "python3"
        self._port = port
        self._data_dir = data_dir
        self._api_key = api_key or None
        self._env = dict(os.environ if env is None else env)
        self._runner = runner
        self._clock = clock
        self._lock = threading.Lock()
        self._plan_lock = threading.Lock()
        self._launch: _Launch | None = None
        self._install: _Launch | None = None   # `strata install` for a model's newer files (install())
        self._install_output: deque[str] = deque(maxlen=OUTPUT_LINES)
        self._active: str | None = None
        self._output: deque[str] = deque(maxlen=OUTPUT_LINES)  # the last output of Strata: a launch, or its setup (install)
        self._output_label: str | None = None                   # what that output belongs to (Logs page)
        self._outputs: dict[str, deque[str]] = {}  # the last launch's output per model
        self._busy = False  # an unload or shutdown is in progress
        self._placeholder = placeholder or _NoPlaceholder()

    # ---- state

    @property
    def active(self) -> str | None:
        """The model this supervisor last started, until it is confirmed unloaded."""
        return self._active

    def launch_running(self) -> bool:
        launch = self._launch
        return launch is not None and launch.process.poll() is None

    def last_launch(self) -> tuple[str, float, bool] | None:
        """The last `strata launch` of this supervisor: model name, start time, still running. None before the first."""
        launch = self._launch
        if launch is None:
            return None
        return launch.name, launch.started, launch.process.poll() is None

    @property
    def busy(self) -> bool:
        """True while an unload or the container stop runs."""
        return self._busy

    def launch_error(self, name: str) -> str | None:
        """Strata's message when the last launch of `name` ended with an error; None while it runs or after a success."""
        launch = self._launch
        if launch is None or launch.name != name or launch.process.poll() is None:
            return None
        return launch.error

    def launch_note(self, name: str) -> str | None:
        """Our words under launch_error() (launch_notes.py), or None."""
        error = self.launch_error(name)
        return self._launch.explain(error) if error and self._launch.explain else None

    def picked(self, name: str) -> list[str]:
        """What start()'s `pick` kept of the output of this config's last launch, each once."""
        launch = self._launch
        return list(launch.picked) if launch is not None and launch.name == name else []

    def rename_output(self, name: str, new_name: str) -> None:
        """The last launch's output goes with a renamed config."""
        if name != self._active and name in self._outputs:
            self._outputs[new_name] = self._outputs.pop(name)
            if self._output_label == name:
                self._output_label = new_name

    def forget_output(self, name: str) -> None:
        """Drop the kept output of a model whose settings were deleted."""
        if name != self._active:
            self._outputs.pop(name, None)

    @property
    def output_label(self) -> str | None:
        """The model whose launch, or the file whose update, wrote the last output (output())."""
        return self._output_label

    def output(self, name: str | None = None) -> list[str]:
        """Output of the last launch, or of the last launch of one model (kept until the container ends)."""
        if name is None:
            return list(self._output)
        return list(self._outputs.get(name, ()))

    def status(self, name: str) -> RuntimeStatus:
        args = [self._strata, "runtime", "status", "--profile", profile_of(name), "--output", "json"]
        code, stdout = self._runner(args, STATUS_TIMEOUT_S)
        status = parse_runtime_status(stdout)
        if status.state == "unknown" and code != 0 and status.error == "status output has no state":
            return RuntimeStatus("unknown", status.raw, f"exit code {code}: {status.error}")
        return status

    # ---- load

    def _preset_file(self, preset: str) -> Path:
        """Where Strata reads its presets (strata_cli/launch/store.py preset_dir(), strata_control/profiles.py profile_dir())."""
        config = self._env.get("XDG_CONFIG_HOME") or Path(self._env.get("HOME") or Path.home()) / ".config"
        return Path(config) / "strata" / "launch-presets" / f"{preset}.json"

    def _write_extra(self, preset: str, extra: dict[str, str] | None) -> list[str]:
        """Write the engine flags `--set` would drop (model_config.preset_extra()) into a preset; the flags that name it. Written new
        for every launch and removed after it, so nothing in it lives on. Nothing to pass on: no preset."""
        if not extra:
            return []
        path = self._preset_file(preset)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"extra": extra}), encoding="utf-8")
        except OSError as exc:   # never start without them unsaid: a RAM budget keeps the model within the RAM there is
            raise LaunchError(f"Could not pass {', '.join(sorted(extra))} on to Strata: {exc}") from exc
        return ["--preset", preset]

    def _remove_extra(self, preset: str) -> None:
        try:
            self._preset_file(preset).unlink(missing_ok=True)
        except OSError:
            pass   # the next launch writes it new, and only a launch that wrote it names it

    def build_args(self, name: str, model_flags: list[str]) -> list[str]:
        args = [
            self._strata, "launch", "--no-tui", "--yes",
            "--access", "lan", "--port", str(self._port), "--data-dir", str(self._data_dir),
            "--save-preset", check_model_name(name),
        ]
        args += model_flags
        if self._api_key:
            args += ["--api-key-env", "STRATA_LAUNCH_KEY"]
        return args

    def plan(self, name: str, model_flags: list[str], extra: dict[str, str] | None = None) -> tuple[int, str]:
        """`strata launch --plan --output json` with the same flags a load would use. Changes nothing."""
        with self._plan_lock:   # one preset file for all plans
            try:
                return self._plan(name, [*self._write_extra(PLAN_PRESET, extra), *model_flags])
            except LaunchError as exc:
                return -1, str(exc)
            finally:
                if extra:
                    self._remove_extra(PLAN_PRESET)

    def _plan(self, name: str, model_flags: list[str]) -> tuple[int, str]:
        args = self.build_args(name, model_flags)
        args.insert(2, "--plan")
        args[3:3] = ["--output", "json"]
        env = dict(self._env)
        env.pop("STRATA_LAUNCH_KEY", None)
        if self._api_key:
            env["STRATA_LAUNCH_KEY"] = self._api_key
        forget_hardware()
        try:
            done = subprocess.run(args, capture_output=True, text=True, timeout=PLAN_TIMEOUT_S, check=False,
                                  env=env, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return -1, str(exc)
        return done.returncode, done.stdout if done.stdout.strip() else done.stderr

    def start(self, name: str, model_flags: list[str], before: Callable[[], None] | None = None,
              explain: Callable[[str], str | None] | None = None, setup_flags: list[str] | None = None,
              extra: dict[str, str] | None = None, pick: Callable[[str], str | None] | None = None) -> None:
        """Start `strata launch` in the background. Refuses while anything is loaded or busy. `before` runs right before
        the start, only when it is not refused: nothing uses this config's files then. `explain` gives a line of our
        own to put under an output line of Strata's, or None. `setup_flags`: run Strata's setup with these flags first
        (Hy4.1-Flash, which `strata launch` does not download), then the launch, both as one process (setup_then_launch.py).
        `extra`: engine flags for a preset file (_write_extra()). `pick` gives what the pages keep of an output line
        (picked()), or None."""
        check_model_name(name)
        with self._lock:
            if self._busy:
                raise LaunchError("An unload is in progress.")
            if self.launch_running():
                raise LaunchError(f"{self._launch.name} is still loading.")
            if self.install_running():
                raise LaunchError("Strata is downloading model files. Wait until it has finished, or cancel it on the Downloads page.")
            if self._active is not None:
                current = self.status(self._active)
                if not current.unloaded:
                    raise LaunchError(f"{self._active} is {current.state}. Unload it first.")
                self._active = None
            env = dict(self._env)
            env.pop("STRATA_LAUNCH_KEY", None)
            if self._api_key:
                env["STRATA_LAUNCH_KEY"] = self._api_key  # not on the command line, so not in the process list
            # strata launch is Python: into a pipe it would hold its lines back in a buffer, and the download
            # progress would only arrive at the end. Unbuffered, every line reaches the UI at once.
            env["PYTHONUNBUFFERED"] = "1"
            if before is not None:
                before()
            args = self.build_args(name, [*self._write_extra(EXTRA_PRESET, extra), *model_flags])
            if setup_flags is not None:
                setup_env, unset = self._setup_env()
                steps = [{"args": self._setup_args(setup_flags), "env": setup_env, "unset": unset, "cwd": str(self._setup_py.parent)},
                         {"args": args}]
                args = [sys.executable, "-I", str(SETUP_THEN_LAUNCH), json.dumps(steps)]
            self._output = deque(maxlen=OUTPUT_LINES)
            self._outputs[name] = self._output
            self._output_label = name
            forget_hardware()
            self._placeholder.release()  # `strata launch` treats a busy port as a conflict
            # SIGINT must reach the launch: it is how it cancels a download cleanly. The child starts with
            # default handlers because exec resets handled signals, and this process never ignores SIGINT.
            # Own session, so the whole group (launch plus its setup.py child) can be signalled.
            try:
                process = subprocess.Popen(
                    args,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    errors="replace",
                    env=env,
                    start_new_session=True,
                )
            except OSError as exc:
                self._placeholder.try_hold()
                raise LaunchError(f"Could not start strata launch: {exc}") from exc
            launch = _Launch(name, process, self._clock(), explain=explain, pick=pick,
                             after=(lambda: self._remove_extra(EXTRA_PRESET)) if extra else None)
            self._launch = launch
            self._active = name
        threading.Thread(target=self._follow, args=(launch,), daemon=True).start()

    def _setup_args(self, flags: list[str]) -> list[str]:
        return [str(self._python), str(self._setup_py), "--yes", "--no-start", *flags, "--data-dir", str(self._data_dir)]

    def _setup_env(self) -> tuple[dict[str, str], list[str]]:
        """What Strata's setup needs in its environment, and what must not be there: as `strata launch` starts it."""
        return ({"STRATA_CONTROL_INSTALL": "1", "STRATA_NEED_ENGINE": "1", "PYTHONNOUSERSITE": "1",
                 "PYTHONPATH": str(self._setup_py.parent), "PYTHONUNBUFFERED": "1"},
                ["STRATA_LAUNCH_KEY", "PYTHONHOME", "VIRTUAL_ENV", "STRATA_ALLOW_NO_ENGINE"])

    # ---- newer model files

    def install_running(self) -> bool:
        install = self._install
        return install is not None and not install.settled   # until its error and `after` are done with, too

    def install(self, label: str, family: str, model: str, vision: bool, *, what: str = "setup",
                before: Callable[[], None] | None = None, after: Callable[[], None] | None = None,
                flags: list[str] | None = None) -> None:
        """Run Strata's setup again for one installed model, in the background. That is how Strata gets a newer file
        of a model ("re-run setup for it", strata_cli/launch/screens.py): setup checks the files under their current
        names and downloads what is missing (inkling_family.files_of). A first download is the same call (`what`
        "download", with the config's own `flags`, model_config.setup_flags()). Not while a model is loading or
        unloading. A loaded model goes on (setup.py credit_running_strata_vram() reckons with one, Strata 0.2.46);
        whether this run may touch its files is the queue's question (web/downloads.py), asked again in `before`.

        `before` runs once nothing else can start any more and may refuse with a LaunchError, `after` when setup has ended, however it ended (or could not
        start): the newer file of the same name (api._update_revision()).

        Not `strata install`: in Strata's Docker image (0.2.24) it looks for setup.py in STRATA_INSTALL_DIR
        (/data/install), where there is none, and stops with "this folder has no installer (setup.py)". So setup.py
        is started the way `strata launch` starts it (runner.py: STRATA_CONTROL_INSTALL=1, PYTHONPATH and cwd the
        Terminal folder, `--yes --no-start`). Checked after every Strata update whether `strata install` works in the
        image (IMPLEMENTATION.md, section 15); then this goes back to `strata install`."""
        with self._lock:
            self._check_install_free()
            terminal = self._setup_py.parent
            args = self._setup_args(flags or ["--family", family, "--model", model, "--vision", "yes" if vision else "no"])
            extra, unset = self._setup_env()
            env = {**{k: v for k, v in self._env.items() if k not in unset}, **extra}
            self._install_output = deque(maxlen=OUTPUT_LINES)
            # Strata's setup is part of what a launch does too, so the Logs page shows it in the launch output
            self._output = self._install_output
            self._output_label = f"{'download' if what == 'download' else 'update'} of {label}"
            try:
                if before:
                    before()
                process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                           text=True, errors="replace", env=env, cwd=str(terminal), start_new_session=True)
            except OSError as exc:
                if after:
                    after()
                raise LaunchError(f"Could not start Strata's setup: {exc}") from exc
            install = _Launch(label, process, self._clock(), what=what, after=after)
            self._install = install
        threading.Thread(target=self._follow, args=(install, self._install_output, "Strata's setup"), daemon=True).start()

    def _check_install_free(self) -> None:
        if self._busy or self.launch_running():
            raise LaunchError("A model is loading or unloading. Wait until it has finished.")
        if self.install_running():
            raise LaunchError("Strata is already downloading model files.")

    def cancel_install(self, int_wait_s: float = CANCEL_INT_WAIT_S, term_wait_s: float = CANCEL_TERM_WAIT_S) -> None:
        """End a running install() or tier_update(). Blocks until it has ended. The finished pieces stay, so the next
        run goes on there. Setup runs its tools as children, so the signals go to its whole process group."""
        install = self._install
        if install is None or install.process.poll() is not None:
            return
        install.cancelled = True
        _end_group(install.process, int_wait_s, term_wait_s)

    def tier_update(self, label: str, family: str, model: str, before: Callable[[], None] | None = None) -> None:
        """Update an installed Qwen4-35B-A3B Compact or Balanced from the .strata v2 file to v3, in the background:
        Strata's `strata models update <model> --output jsonl` (strata_cli/tier_update_cmd.py, Strata 0.2.30), the
        same code as the desktop app's Update button. It installs a newer Qwen4 engine first when one is needed,
        downloads v3 beside v2, checks it and swaps it in; v2 is deleted last. Running setup again does not do this
        (Strata keeps an installed v2 as it is). Same rules as install(); Strata itself refuses while the loaded
        model reads this file (qwen4_update.running_model_uses())."""
        with self._lock:
            self._check_install_free()
            if before:
                before()
            args = [self._strata, "models", "update", model, "--output", "jsonl"]
            env = dict(self._env)
            env.pop("STRATA_LAUNCH_KEY", None)
            self._install_output = deque(maxlen=OUTPUT_LINES)
            self._output = self._install_output
            self._output_label = f"update of {label}"
            try:
                process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                           text=True, errors="replace", env=env, start_new_session=True)
            except OSError as exc:
                raise LaunchError(f"Could not start Strata's `strata models update`: {exc}") from exc
            install = _Launch(label, process, self._clock(), what="tier")
            self._install = install
        threading.Thread(target=self._follow_tier_update, args=(install, self._install_output), daemon=True).start()

    def _follow_tier_update(self, launch: _Launch, out: deque) -> None:
        """Turn the JSON lines of `strata models update` into log lines; its result decides the error. It ends with
        exit code 0 also when it failed: then the result has updated false and Strata's note."""
        try:
            self._read_tier_update(launch, out)
        finally:
            launch.settled = True

    def _read_tier_update(self, launch: _Launch, out: deque) -> None:
        command = "strata models update"
        done_key = "updated"
        assert launch.process.stdout is not None
        result: dict | None = None
        shown = -1
        checking = False   # Strata sends the SHA-256 check with the download's step name; its "checking …" line comes first
        with launch.process.stdout:
            for raw in launch.process.stdout:
                line = raw.rstrip("\n")
                try:
                    event = json.loads(line)
                except ValueError:
                    event = None
                if not isinstance(event, dict):
                    out.append(line)
                    continue
                kind = event.get("event")
                if kind == "progress" and isinstance(event.get("done"), int) and isinstance(event.get("total"), int) and event["total"] > 0:
                    launch.progress = {"label": "Checking the v3 file" if checking else str(event.get("step") or "Updating").rstrip("…. "),
                                       "done": event["done"], "total": event["total"]}
                    pct = event["done"] * 100 // event["total"]
                    if pct // 5 != shown // 5 or event["done"] >= event["total"]:   # one log line per 5 %
                        shown = pct
                        out.append(f"{event.get('step') or 'Updating'} {event['done'] / 1e9:.2f} of {event['total'] / 1e9:.2f} GB")
                elif kind == "line":
                    text = str(event.get("text") or "")
                    checking = text.lower().startswith("checking ")
                    out.append(text)
                elif kind == "result":
                    result = event
                    out.append("[result] " + json.dumps({k: v for k, v in event.items() if k not in ("schema_version", "ok", "event")}))
                elif event.get("ok") is False:
                    result = {done_key: False, "note": str((event.get("error") or {}).get("message") or "")}
                    out.append(f"strata: {result['note']}")
                else:
                    out.append(line)
        launch.exit_code = launch.process.wait()
        out.append(f"[{command} ended with exit code {launch.exit_code}]")
        if launch.cancelled:
            launch.exit_code = launch.exit_code or 130
        elif result is not None and not result.get(done_key) and result.get("needed", True) is not False:
            launch.error = str(result.get("note") or "") or f"`{command}` did not finish; the log says more."
            launch.exit_code = launch.exit_code or 1   # the page tells a finished update by exit code 0
        elif launch.exit_code:
            launch.error = failure_message(list(out), launch.exit_code, command)
        elif result is None:
            launch.error = f"`{command}` gave no result; the log says more."
            launch.exit_code = 1

    def install_state(self) -> dict:
        """The last update run: what it updates, whether it runs, Strata's message when it failed, its last lines."""
        install = self._install
        if install is None:
            return {"label": None, "started": None, "running": False, "exit_code": None, "error": None, "lines": [], "what": None, "cancelled": False}
        return {"label": install.name, "started": install.started, "running": self.install_running(), "exit_code": install.exit_code,
                "error": install.error, "cancelled": install.cancelled, "lines": list(self._install_output)[-40:], "what": install.what,
                "progress": install.progress if install.what == "tier" else setup_progress(list(self._install_output)[-20:])}

    def _follow(self, launch: _Launch, out: deque | None = None, what: str = "strata launch") -> None:
        assert launch.process.stdout is not None
        out = self._outputs[launch.name] if out is None else out
        with launch.process.stdout:
            for line in launch.process.stdout:
                text = line.rstrip("\n")
                # setup rewrites its progress line many times a second: keep the last one only, or a big download
                # pushes everything else out of the kept output
                now, last = SETUP_PROGRESS.match(text), SETUP_PROGRESS.match(out[-1]) if out else None
                if now and last and now.group(1) == last.group(1):
                    out[-1] = text
                else:
                    out.append(text)
                note = launch.explain(line) if launch.explain else None
                if note:
                    out.append(note)
                kept = launch.pick(line) if launch.pick else None
                if kept and kept not in launch.picked:
                    launch.picked.append(kept)
        launch.exit_code = launch.process.wait()
        out.append(f"[{what} ended with exit code {launch.exit_code}]")
        # an unload cancels a launch with SIGINT, cancel_install() a setup: no error then
        if launch.exit_code and not launch.cancelled and not (self._busy and launch is self._launch):
            launch.error = failure_message(list(out), launch.exit_code, what)
        try:
            if launch.after:
                launch.after()
        finally:
            launch.settled = True

    def tick(self) -> None:
        """Called about once a second: take the API port back when nothing serves on it any more.

        Not while a launch runs (it may bind the port any moment) or during an unload or shutdown.
        While Strata's server listens, the bind just fails.
        """
        with self._lock:
            if self._busy or self._placeholder.held or self.launch_running():
                return
            self._placeholder.try_hold()

    # ---- unload

    def unload(self) -> RuntimeStatus:
        """Stop the active model and wait until the status says `stopped`. Blocks; run it in a thread."""
        with self._lock:
            if self._busy:
                raise LaunchError("An unload is already in progress.")
            name = self._active
            if name is None:
                raise LaunchError("No model was started by this UI.")
            self._busy = True
        out = self._outputs.setdefault(name, deque(maxlen=OUTPUT_LINES))
        try:
            out.append("[unload requested]")
            self._cancel_launch(CANCEL_INT_WAIT_S, CANCEL_TERM_WAIT_S)
            self._runner([self._strata, "launch", "--stop", "--preset", name], UNLOAD_STOP_TIMEOUT_S)
            status = self._wait_unloaded(name, UNLOAD_SETTLE_S)
            out.append(f"[unload finished: {status.state}]")
            if status.unloaded:
                self._active = None
                self._placeholder.hold()
            return status
        finally:
            self._busy = False

    def _wait_unloaded(self, name: str, settle_s: float) -> RuntimeStatus:
        deadline = self._clock() + settle_s
        while True:
            status = self.status(name)
            if status.unloaded or self._clock() >= deadline:
                return status
            time.sleep(UNLOAD_POLL_S)

    def _cancel_launch(self, int_wait_s: float, term_wait_s: float) -> None:
        launch = self._launch
        if launch is None:
            return
        group = launch.process.pid  # start_new_session: the group ID is the launch's PID
        if launch.process.poll() is not None:
            # The launch has ended, but a child (setup.py) may still run in its group. The group ID
            # stays reserved while the group has members, so this cannot hit an unrelated process.
            _signal_group(group, signal.SIGKILL)
            return
        _end_group(launch.process, int_wait_s, term_wait_s)

    # ---- container stop

    def shutdown(self, budget_s: float = SHUTDOWN_BUDGET_S) -> None:
        """Stop everything within budget_s seconds. Called once on SIGTERM; no status polling."""
        start = self._clock()
        with self._lock:
            self._busy = True
            name = self._active
        self._cancel_launch(SHUTDOWN_INT_WAIT_S, SHUTDOWN_TERM_WAIT_S)
        if self.install_running():   # a download of newer files: ended with the container, resumed by the next run
            _signal_group(self._install.process.pid, signal.SIGTERM)
        if name is None:
            return
        remaining = budget_s - (self._clock() - start)
        self._runner([self._strata, "launch", "--stop", "--preset", name], max(remaining, SHUTDOWN_MIN_STOP_S))


def _end_group(process: subprocess.Popen, int_wait_s: float, term_wait_s: float) -> None:
    """End a process started with start_new_session and everything in its group: SIGINT, SIGTERM, then SIGKILL."""
    group = process.pid
    for sig, wait_s in ((signal.SIGINT, int_wait_s), (signal.SIGTERM, term_wait_s)):
        if not _signal_group(group, sig):
            return
        try:
            process.wait(timeout=wait_s)
            break
        except subprocess.TimeoutExpired:
            continue
    else:
        _signal_group(group, signal.SIGKILL)
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
    # The process may have ended while a child (setup.py) still runs in its group.
    _signal_group(group, signal.SIGKILL)


def _signal_group(group: int, sig: signal.Signals) -> bool:
    """Signal a process group. False if the group is gone."""
    try:
        os.killpg(group, sig)
    except ProcessLookupError:
        return False
    except PermissionError:
        return False
    return True
