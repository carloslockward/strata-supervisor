"""What the web API does: status, model settings, plan, load, unload, logs. No HTTP in here (see server.py)."""

from __future__ import annotations

import os
import re
import shutil
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

from ..core import commands, logbuf
from ..core.messages import maybe, strata_error, strata_info, supervisor_error, supervisor_info
from ..core.ownership import Owner
from ..host import memory
from ..host import system_info
from ..host.cpu import CpuLoad, package_temp
from ..host.disks import DiskLoad
from ..host.gpus import GpuSource
from ..host.startup import Report
from ..strata import catalog
from ..strata.engine_report import memory_report
from ..strata import launch_notes, metrics, model_files, own_models, state_fixes
from ..strata import model_config as mc
from ..strata.launcher import LaunchError, Launcher, profile_of
from ..strata.scheduler import OnDemand
from ..strata.placeholder import Placeholder
from . import changelog, dashboard_groups, settings
from .downloads import DownloadQueue, Item

GIB = 1024 ** 3
DOWNLOAD_RESERVE = 5 * 10**9     # kept free beside a queued download: Strata's working room, and never a full disk
HY41_PREPARE = 40 * 10**9        # what Strata's setup wants on top to prepare Hy4.1-Flash (as in plan())

STATUS_CACHE_S = 2.0
LIVE_CACHE_S = 1.0
SPEED_HEALTH_S = 60.0                 # Strata's summary of a running Hy4.1-Flash (AppState._speed_health)
ENGINE_LOG_MAX_BYTES = 1024 * 1024   # over this a load starts a new engine log (AppState._rotate_engine_log)

# Strata prints the start of the key in its launch summary ("API key  647ed19ee7••••"). The key is
# shown only on request (IMPLEMENTATION.md, 5), so that part is hidden in every log the UI serves.
KEY_LINE = re.compile(r"^(\s*API key\s+)\S+")

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def versions(env: dict[str, str] | None = None) -> dict:
    """Versions for the sidebar, set by the Dockerfile from the build arguments. A local run has none of them."""
    env = os.environ if env is None else env
    supervisor = env.get("SUPERVISOR_VERSION") or "dev"
    commit = env.get("SUPERVISOR_COMMIT") or ""
    if supervisor == "dev" and commit:
        supervisor = f"dev ({commit})"
    return {
        "supervisor": supervisor,
        "strata": env.get("SUPERVISOR_STRATA_VERSION") or "unknown",
        "flavor": env.get("SUPERVISOR_STRATA_FLAVOR") or "",
    }


def nemochonk_drafts(row: dict, cfg: mc.ModelConfig) -> bool:
    """Does a load fetch NemoChonk-Nano-95B-A7B's DMTP5 drafter with this config: on where the card drafts with it
    (Strata runs setup again for a missing file, runner.py nemochonk_layer_needed); Strata's choice only for a build not
    installed yet on a card where Strata 0.2.36 drafts by default (catalog.py nemochonk_drafting: probe fields
    dmtp5_possible, dmtp5_default). A build installed without the file starts without it and fetches nothing
    (nemochonk_family.DRAFT_NOT_DOWNLOADED_WORDS; seen locally with 0.2.36). With several requests at once
    the engine does not draft and setup leaves the file out (Strata 0.2.48). Mirrors nemochonkDrafts in js/catalog.js."""
    if cfg.parallel > 1:
        return False
    if cfg.mtp == "on":
        return row.get("dmtp5_possible") is not False
    return not cfg.mtp and row.get("dmtp5_default") is True and not row.get("installed")


def glimmer_drafts(row: dict, cfg: mc.ModelConfig) -> bool:
    """Does a load fetch Muse-Glimmer 1.5 30B's DFlash-2 drafter with this config: on always (setup runs again when the
    installed build has none, runner.py desc_matches); Strata's choice for a build not installed yet, where Strata's
    plan drafts (native_fit "dflash"). Mirrors glimmerDrafts in js/catalog.js."""
    return cfg.mtp == "on" or (not cfg.mtp and not row.get("installed") and (row.get("native_fit") or {}).get("dflash") is True)


def is_picture_file(name: object) -> bool:
    """A picture reader's file: "…-Vision.strata", or "mmproj-….gguf" beside a GGUF build. Fetched with pictures on only."""
    return "vision" in str(name).lower() or str(name).lower().startswith("mmproj-")


def _with_options(files: list[dict], row: dict, cfg: mc.ModelConfig) -> list[dict]:
    """The files a native build fetches with this config's options: no MTP sidecar with mtp off (Ling-3.2-Air,
    Qwen4-35B-A3B), no DFlash 2 drafter with the drafter off (Inkling-2-Mini), for Qwen4's .strata builds the PLE table chosen (q4 or q8) and the Loop file with Loop on, and for its GGUF
    builds with the choice the table chosen (default or bf16, in place of shard 2), NemoChonk-Nano-95B-A7B's DMTP5
    drafter and Muse-Glimmer 1.5 30B's DFlash-2 drafter when they draft (nemochonk_drafts, glimmer_drafts; catalog.py option_files). Strata's plan for this computer stays where the config says nothing."""
    out = list(files)
    extra = row.get("option_files") or {}
    if cfg.family == mc.NEMOCHONK:
        dmtp5 = extra.get("dmtp5")
        if nemochonk_drafts(row, cfg) and isinstance(dmtp5, dict) and isinstance(dmtp5.get("bytes"), int):
            out.append(dmtp5)
        return out
    if cfg.family == mc.GLIMMER:
        dflash = extra.get("dflash")
        if glimmer_drafts(row, cfg) and isinstance(dflash, dict) and isinstance(dflash.get("bytes"), int):
            out.append(dflash)
        return out
    if cfg.family in mc.MTP_SIDECAR_FAMILIES and cfg.mtp == "off":
        out = [f for f in out if "-mtp." not in str(f.get("name", "")).lower()]
    elif cfg.mtp == "off":
        # `--drafting off`: setup does not fetch Inkling-2-Mini's drafter dflash2.safetensors (setup.py want_drafter), nor
        # Hy4.1-Flash's DFly2.1 file (mc.hy41_setup_flags)
        out = [f for f in out if not str(f.get("name", "")).lower().startswith("dflash2.") and "dfly" not in str(f.get("name", "")).lower()]
    choice = cfg.hy4_engram or cfg.ple   # Hy4.1-Flash's Engram table (0.2.47), Qwen4's PLE table
    ple = extra.get(choice) if choice else None
    if isinstance(ple, dict) and isinstance(ple.get("bytes"), int):
        if ple.get("replaces"):  # a GGUF build's table (Strata 0.2.32: default or bf16) in place of its shard 2
            gone = {ple["replaces"], ple.get("name")}
            out = [f for f in out if f.get("name") not in gone] + [{"name": ple["name"], "bytes": ple["bytes"]}]
        else:
            out = [f for f in out if "-ple-" not in str(f.get("name", "")).lower()] + [ple]
    loop = extra.get("loop")
    if cfg.loop == "on" and isinstance(loop, dict) and isinstance(loop.get("bytes"), int):
        out.append(loop)
    return out


def _with_old_reader(files: list[dict], row: dict, folder: Path | None) -> list[dict]:
    """Hy4.1-Flash: the picture reader an older Strata wrote (catalog `old_files`) in place of the one offered now, when only
    the old one is on disk: Strata's setup keeps it and downloads no other (setup.py hy4_gguf_fetch)."""
    old = next((n for n in row.get("old_files") or [] if is_picture_file(n) and folder and (folder / n).is_file()
                and not (folder / f"{n}.part").exists()), None) if row.get("hy41") else None
    if old is None:
        return files
    return [{"name": old, "bytes": (folder / old).stat().st_size}
            if is_picture_file(f.get("name")) and not (folder / str(f["name"])).is_file() else f for f in files]


def _with_older_shard(files: list[dict], row: dict, folder: Path | None) -> list[dict]:
    """Qwen4's Unsloth builds: the size of an earlier published shard 1 that is on disk whole (catalog `shard1_pins`) in place
    of the one Strata downloads now. Strata uses the old file as it is, so the count would never reach its total."""
    pins = row.get("shard1_pins")
    if not pins or folder is None:
        return files
    path = folder / str(pins["file"])
    if path.with_name(path.name + ".part").exists() or not path.is_file():
        return files
    size = path.stat().st_size
    if not any(size == p[0] for p in pins["pins"]):
        return files
    return [{**f, "bytes": size} if f.get("name") == pins["file"] else f for f in files]


GROUPS_FILE = "model-config-groups"   # the config groups among the files of the TOML View (settings_toml())


@dataclass
class AppState:
    """Everything the API needs. Built once by the supervisor."""

    report: Report
    launcher: Launcher
    placeholder: Placeholder
    store: mc.ConfigStore
    gpu_source: GpuSource | None
    strata_bin: Path
    python_bin: Path
    engine_log_dir: Path                          # Strata's launch folder: <name>.json, .choices.json, .engine.log
    allowed_hosts: frozenset[str] = frozenset()
    test_system: bool = False                     # TEST_SYSTEM=true: the page shows a red TEST on its logo
    cgroup_dir: Path = Path("/sys/fs/cgroup")
    meminfo: Path = Path("/proc/meminfo")
    models_root: Path = Path("/models")           # "Own GGUF files" in the template, mounted read-only
    strata_models_dir: Path | None = None         # the models Strata downloaded itself, for their architectures
    runner: Callable[[list[str], float], tuple[int, str]] = commands.run_command
    data_dir: Path | None = None                  # /data: Strata's own files of a config (_rename_strata_files)
    config_dir: Path | None = None                # /config: models/ and supervisor-settings/
    owner: Owner = Owner(99, 100)                 # PUID/PGID for the files written to /config
    changelog_path: Path = field(default_factory=changelog.default_path)
    unload_result: dict | None = None
    unload_error: str | None = None
    on_demand: OnDemand | None = None             # ON_DEMAND=1: loads and unloads for the API (strata/scheduler.py)
    served_cache: dict = field(default_factory=dict, repr=False)   # Strata's entry for the loaded model (web/models_api.py)
    _status_cache: commands.Cached | None = field(default=None, repr=False)
    _models_cache: commands.Cached | None = field(default=None, repr=False)
    _catalog_cache: commands.Cached | None = field(default=None, repr=False)
    _speed_kept: tuple | None = None   # _speed_health(): (launch, time, text)
    _helper_kept: tuple | None = None  # _helper_experts(): (launch, figures or None)
    _set_up_again: bool = False   # the running load fetches a build Strata still lists as installed (_runs_setup_again)
    _gpu_cache: commands.Cached | None = field(default=None, repr=False)
    _own_cache: commands.Cached | None = field(default=None, repr=False)
    _trained_cache: commands.Cached | None = field(default=None, repr=False)
    _live_cache: commands.Cached | None = field(default=None, repr=False)
    _hardware_cache: commands.Cached | None = field(default=None, repr=False)
    _cpu_load: CpuLoad | None = field(default=None, repr=False)
    disk_load: DiskLoad = field(default_factory=DiskLoad, repr=False)   # the disks chosen on the Settings page
    _identified: dict = field(default_factory=dict, repr=False)     # folder path -> (own_models.folder_key, answer)
    _identify_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def __post_init__(self) -> None:
        self._gpu_cache = commands.Cached(self._query_gpus, STATUS_CACHE_S)  # one nvidia-smi run per 2 s, not per tab
        self._cpu_load = CpuLoad()  # the dashboard's Load line: the host's CPU load from /proc/stat
        self._hardware_cache = commands.Cached(self._read_hardware, 60)  # the Hardware page's overview; a power limit may change
        self._status_cache = commands.Cached(self._model_state, STATUS_CACHE_S)
        self._models_cache = commands.Cached(lambda: catalog.installed_models(self.strata_bin, self.runner), 30)
        self._trained_cache = commands.Cached(
            lambda: own_models.strata_contexts(self.strata_models_dir) if self.strata_models_dir else {}, 60)
        self._own_cache = commands.Cached(lambda: own_models.scan(self.models_root, self.strata_models_dir), 10)
        self._catalog_after_install: float | None = None
        self._running_mark: dict | None = None   # the update mark of the entry whose update runs (model_files())
        self._catalog_after_launch: float | None = None
        self.downloads = DownloadQueue(self.launcher, self._start_item, self._item_blocked, self._item_ended, supervisor_error, self._no_room,
                                       self._discard_download, self._downloads_held_back)
        self._live_cache = commands.Cached(self._live, LIVE_CACHE_S)  # one /metrics read per second, not per tab
        # Strata's list is read again only on events, no timer (user, 2026-12-13; IMPLEMENTATION.md section 7):
        # container start, after a launch, an update or a delete, and when the page opens the Models page, the config
        # list or a config form (models(fresh=True)). A failed read is retried after commands.ERROR_TTL_S.
        self._catalog_cache = commands.Cached(lambda: catalog.model_catalog(self.python_bin, self.strata_bin, self.runner), float("inf"))

    # ---- read

    def _model_state(self) -> dict:
        self._after_launch()
        active = self.launcher.active
        state: dict = {"active": active, "launch_running": self.launcher.launch_running(), "busy": self.launcher.busy}
        if active:
            status = self.launcher.status(active)
            # `strata runtime status` reports Strata's state; an error there is Strata's (messages.py). While an unload
            # stops the engine, Strata may not answer a status check in time, and it answers "The helper program …
            # stopped by itself" (exit 3) as the engine ends: both are expected, so they are information, not shown
            # (user, 2026-12-13 for the exit-3 answer; the status timeout during an unload, 2026-12-20).
            if self.launcher.busy:
                note = "Strata is still stopping the model; checking again." if status.error else None
                maybe(supervisor_info, note, "model-state-unloading")
                error = None
            else:
                error = maybe(strata_error, status.error, "model-state")
            state.update(state=status.state, error=error,
                         phase=status.raw.get("phase"), exit_code=status.raw.get("exit_code"))
            launch_error = self.launcher.launch_error(active)
            state["launch_error"] = maybe(strata_error, launch_error, "launch")
            state["launch_note"] = self.launcher.launch_note(active)
            state["dropped"] = [] if state["state"] == "stopped" else self._dropped(active)
        else:
            state.update(state="stopped", error=None, phase=None, exit_code=None, launch_error=None, launch_note=None, dropped=[])
        state["download"] = self._download_size(active) if active and state["launch_running"] else None
        if state["download"] is not None:
            # read along with the download bar, not on its own (user, 2026-12-13): no polling of the disk otherwise
            state["download"]["free_bytes"] = self._free_bytes()
        return state

    def _dropped(self, name: str) -> list[dict]:
        """The settings Strata left out at this load (launch_notes.py): its sentence and ours, shown until the unload."""
        lines = self.launcher.picked(name)
        if not lines:
            return []
        try:
            typed = self.store.load(name).extra_set
        except mc.ConfigError:
            typed = []
        load = (self.launcher.last_launch() or (None, None))[1]   # in the key: logged once per load
        return [{"strata": strata_info(line, key=f"dropped-{load}-{i}"),
                 "note": supervisor_info(launch_notes.dropped_note(line, typed, versions()["strata"]), key=f"dropped-note-{load}-{i}")}
                for i, line in enumerate(lines)]

    def _free_bytes(self) -> int | None:
        """Free space where Strata puts its downloads."""
        if self.strata_models_dir is None:
            return None
        try:
            return shutil.disk_usage(self.strata_models_dir).free
        except OSError:
            return None

    def _after_launch(self) -> None:
        """A finished `strata launch` may have downloaded the model and written Strata's run settings again, which
        is what Strata's "installed" follows: Strata's list and the trained contexts are read again at the next use.
        Runs in the same status read that first reports the launch as ended, so the page's reload of /api/models
        after that change gets the new list (bug "not downloaded yet", 2026-12-06)."""
        last = self.launcher.last_launch()
        if last is None or last[2] or self._catalog_after_launch == last[1]:
            return
        self._catalog_after_launch = last[1]
        self._catalog_cache.invalidate()
        self._trained_cache.invalidate()

    def _hy41_files(self, cfg: mc.ModelConfig) -> tuple[Path, list[dict]]:
        """A Hy4.1-Flash build Strata downloads itself: its first file, and every file this config needs."""
        row = next((r for r in self._catalog_cache.get().get("rows") or []
                    if r.get("family") == cfg.family and str(r.get("model", "")).lower() == cfg.model.lower()), None) or {}
        files = [f for f in row.get("files") or [] if isinstance(f, dict) and f.get("name")
                 and (cfg.vision != "off" or not is_picture_file(f["name"]))]
        folder = self.strata_models_dir / mc.HY4
        single = cfg.model.upper().startswith("GSQ-RCO-")   # one file and the shared Engram table (0.2.45), not two shards
        first = files[0]["name"] if files else f"Hy4.1-flash-{cfg.model}{'' if single else '-00001-of-00002'}.gguf"
        return folder / str(first), _with_old_reader(_with_options(files, row, cfg), row, folder)

    def _hy41_launch(self, cfg: mc.ModelConfig) -> tuple[mc.ModelConfig, list[str] | None]:
        """How a load of Hy4.1-Flash runs: with the path of its first file, and Strata's setup before it when a file is
        missing. `strata launch` refused to download it in Strata 0.2.43. In 0.2.45 it would, but without the path its start
        with pictures stops ("pictures require the model and its vision shard", runner.py build_config(), read). Returns the
        config with that path, and the setup's flags or None. Every other config, and own GGUF files, unchanged."""
        if not mc.is_hy41(cfg):
            return cfg, None
        if cfg.model_path or self.strata_models_dir is None:
            return cfg, None
        first, files = self._hy41_files(cfg)
        whole = bool(files) and all((first.parent / str(f["name"])).is_file()
                                    and not (first.parent / f"{f['name']}.part").exists() for f in files)
        return replace(cfg, model_path=str(first)), None if whole else mc.hy41_setup_flags(cfg)

    def _speed_health(self, name: str) -> str | None:
        """Strata's one-line summary for a running Hy4.1-Flash (`strata launch --status`, 0.2.43): where the experts are,
        the context cache, the drafter, and a warning when another program takes VRAM. Asked once a minute."""
        try:
            if not mc.is_hy41(self.store.load(name)):
                return None
        except mc.ConfigError:
            return None
        now, key = time.monotonic(), (name, (self.launcher.last_launch() or (None, None))[1])
        if self._speed_kept is None or self._speed_kept[0] != key or now - self._speed_kept[1] >= SPEED_HEALTH_S:
            _, stdout = self.runner([str(self.strata_bin), "launch", "--status", "--output", "json"], 30)
            data = commands.first_json(stdout)
            rows = (data.get("running") if isinstance(data, dict) else None) or []
            row = next((r for r in rows if isinstance(r, dict) and r.get("name") == name), {})
            text = (row.get("speed_health") or {}).get("summary")
            self._speed_kept = (key, now, text if isinstance(text, str) and text else None)
        text = self._speed_kept[2]
        return strata_info(text, key="speed-health") if text else None

    def _helper_experts(self, name: str) -> dict | None:
        """The experts on the helper card (GiB, and their number or their share of all), from the engine's log: Strata's /metrics counts the main card's only. Read once
        per launch, when the model is ready: the engine writes it while it starts."""
        key = (name, (self.launcher.last_launch() or (None, None))[1])
        if self._helper_kept is None or self._helper_kept[0] != key:
            report = memory_report(self.engine_log_dir / f"{name}.engine.log") or {}
            found = {"gib": report["helper_experts_gib"], "count": report.get("helper_experts"),
                     "share": report.get("helper_experts_share"), "in_cache_mib": report.get("helper_in_cache_mib", False)} if "helper_experts_gib" in report else None
            self._helper_kept = (key, found)
        return self._helper_kept[1]

    def _runs_setup_again(self, cfg: mc.ModelConfig) -> bool:
        """Does a load of a Muse-Glimmer build run Strata's setup again, although Strata lists the build as installed
        (its run config stays when files are deleted on the Models page, or when a download was cancelled)? Then setup
        fetches the drafter by Strata's plan like a first install (setup.py install_glimmer), so it belongs in the
        download size. True when the model file or, with pictures on, the picture reader is missing, or the drafter is
        half downloaded. Asked once, when the load starts: later the files are there and the total would jump."""
        if cfg.family != mc.GLIMMER or cfg.model_path or self.strata_models_dir is None:
            return False
        row = next((r for r in self._catalog_cache.get().get("rows") or []
                    if r.get("family") == cfg.family and str(r.get("model", "")).lower() == cfg.model.lower()), None)
        if not row or not row.get("installed") or not row.get("folder"):
            return False
        folder = self.strata_models_dir / str(row["folder"])
        needed = [str(f["name"]) for f in row.get("files") or [] if isinstance(f, dict) and f.get("name")
                  and (cfg.vision != "off" or not is_picture_file(f["name"]))]
        drafter = ((row.get("option_files") or {}).get("dflash") or {}).get("name")
        return (any(not (folder / name).is_file() for name in needed)
                or bool(drafter and (folder / f"{drafter}.part").exists()))

    def _download_size(self, name: str) -> dict | None:
        """While a Strata model loads: how big its folder is now and how big the download is in all.

        A second source for the download progress, independent of what `strata launch` prints. The page shows a
        percentage only while the folder grows. None for own GGUF files or when the version is not in the catalog.
        """
        if self.strata_models_dir is None:
            return None
        try:
            cfg = self.store.load(name)
        except mc.ConfigError:
            return None
        return self._size_of(cfg, self._set_up_again)

    def _size_of(self, cfg: mc.ModelConfig, set_up_again: bool) -> dict | None:
        """The bytes on disk and in all of the files this config needs (_download_size())."""
        if cfg.model_path or self.strata_models_dir is None:
            return None
        rows = [r for r in (self._catalog_cache.get().get("rows") or [])
                if str(r.get("model", "")).lower() == cfg.model.lower() and (not cfg.family or r.get("family") == cfg.family)]
        if len(rows) != 1 or not rows[0].get("folder") or not isinstance(rows[0].get("download_gb"), (int, float)):
            return None
        row = rows[0]
        wanted = str(row["folder"]).lower()
        try:
            folder = next((p for p in self.strata_models_dir.iterdir() if p.name.lower() == wanted), None)
        except OSError:
            folder = None
        if row.get("native") and isinstance(row.get("files"), list):
            # One folder holds every build of the family (and Hy4-Flash's shared Engram file): count only this
            # build's files, the picture reader's only when pictures are on.
            files = [f for f in row["files"] if isinstance(f, dict) and isinstance(f.get("bytes"), int)
                     and (cfg.vision != "off" or not is_picture_file(f.get("name", "")))]
            files = _with_options(files, {**row, "installed": False} if set_up_again else row, cfg)
            files = _with_older_shard(_with_old_reader(files, row, folder), row, folder)
            if not files:
                return None
            names = [str(f["name"]) for f in files]
            # exact: counted file by file and piece by piece, so the page may show it beside Strata's line
            return {"bytes": model_files.files_bytes(folder, names) if folder else 0,
                    "total_bytes": sum(f["bytes"] for f in files), "exact": True,
                    "writing": bool(folder) and model_files.being_written(folder, names)}
        if isinstance(row.get("download_files"), list):
            # Flash-Next, Qwen3.6 and Ornith: their files by name and pinned size, counted by Strata's finished pieces too
            files = [f for f in row["download_files"] if cfg.vision != "off" or not f["vision"]]
            by_folder: dict[Path, list[str]] = {}
            for f in files:
                path = self.strata_models_dir / f["name"]
                by_folder.setdefault(path.parent, []).append(path.name)
            return {"bytes": sum(model_files.files_bytes(d, names) for d, names in by_folder.items()),
                    "total_bytes": sum(f["bytes"] for f in files), "exact": True,
                    "writing": any(model_files.being_written(d, names) for d, names in by_folder.items())}
        size = model_files.folder_bytes(folder) if folder else 0
        return {"bytes": size, "total_bytes": int(row["download_gb"] * 1e9)}

    def hardware(self) -> dict:
        return self._hardware_cache.get()

    def _read_hardware(self) -> dict:
        """System, CPU and card details for the Hardware page (host/system_info.py). Each part on its own: what the
        container cannot read stays empty (the page says "unknown"), and nothing else depends on it."""
        def safe(read, empty):
            try:
                return read()
            except Exception as exc:  # noqa: BLE001 - an odd file or tool must never break the page
                logbuf.log("[!]", f"Hardware overview: {exc}")
                return empty
        backend = self.report.backend
        details = safe(lambda: system_info.nvidia_details(self.runner) if backend == "cuda"
                       else system_info.amd_details() if backend == "hip" else {}, {})
        return {
            "system": safe(lambda: system_info.system(meminfo=memory.read_meminfo(self.meminfo)), {}),
            "cpu": safe(system_info.cpu, {}),
            "gpu_details": {str(k): v for k, v in details.items()},
        }

    def _query_gpus(self) -> dict:
        if self.gpu_source is None:
            return {"gpus": [], "gpu_error": None}
        result = self.gpu_source.query()
        return {"gpus": [{**g.__dict__, "vram_free_mib": g.vram_free_mib} for g in result.gpus], "gpu_error": result.error}

    def _placeholder_error(self, model: dict) -> str | None:
        """The placeholder's error, unless Strata's server holds the port. Launcher.tick() tries to take the port back
        every second after a launch, so it notices at once when the model is gone; while Strata serves the model that
        bind fails as it should, and was logged as "Strata Supervisor error: Port … is busy" after every load
        (2026-12-10). Strata's own state says whether its server runs (`ready`); in any other state a busy port is
        reported (another program, or a server that did not go away). Not during an unload either: the engine lets
        the port go only as it ends, and the unload takes the port back when it is done; a port still busy after it
        is reported (user, 2026-12-13). The same while a load runs (`strata launch` running, or Strata's state
        `starting`, about a second after it exits): the engine takes the port; a port still busy after a load that
        did not reach `ready` is reported."""
        if model.get("active") and (model.get("state") in ("ready", "starting") or model.get("busy")
                                    or model.get("launch_running")):
            return None
        return self.placeholder.error

    def status(self) -> dict:
        r = self.report
        gpu_state = self._gpu_cache.get()
        gpus, gpu_error = gpu_state["gpus"], maybe(supervisor_error, gpu_state["gpu_error"], "gpu-query")
        model = dict(self._status_cache.get())
        model["busy"] = self.launcher.busy
        model["launch_running"] = self.launcher.launch_running()
        own = self.settings()["settings"]   # the defaults when the file cannot be read; the Settings page says why
        return {
            "checks": {"errors": r.errors, "warnings": r.warnings, "notes": r.current_notes(), "backend": r.backend,
                       "can_load": r.can_load, "memory_limit_bytes": r.memory_limit_bytes},
            "model": model,
            "unload": {"result": self.unload_result, "error": self.unload_error},
            "update_run": self._update_run(),
            "downloads": self._downloads_state(),
            "placeholder": {"held": self.placeholder.held, "error": maybe(supervisor_error, self._placeholder_error(model), "placeholder"),
                            "port": r.port},
            "gpus": gpus, "gpu_error": gpu_error,
            "memory": memory.read_meminfo(self.meminfo),
            "limits": memory.memory_limits(self.cgroup_dir, self.meminfo),
            "container_memory": memory.container_usage(self.cgroup_dir),
            "cpu_load": self._cpu_load.read(),
            "cpu_temp_c": package_temp(),   # None without a coretemp/k10temp driver on the host
            "dashboard": {**own["dashboard"]["view"], **own["dashboard"]["model-tiles"]},   # what it shows
            "disks": self.disk_load.read(own["disks"]["monitor"]["ids"]),
            "ports": {"api": r.port, "ui": r.ui_port},
            "on_demand": self.on_demand.state() if self.on_demand is not None else {"enabled": False},
            "versions": versions(),
        }

    def live(self) -> dict:
        """The dashboard's live card: Strata's /metrics for the loaded model (strata/metrics.py)."""
        return self._live_cache.get()

    def _live(self) -> dict:
        model = self._status_cache.get()
        name = model.get("active")
        if not name or model.get("state") != "ready" or self.launcher.busy or self.launcher.launch_running():
            maybe(supervisor_error, None, "live-metrics")
            return {"name": name, "metrics": None, "error": None}
        try:
            data = metrics.fetch(self.report.port, self.report.api_key)
        except metrics.MetricsError as exc:
            return {"name": name, "metrics": None, "error": supervisor_error(exc, key="live-metrics")}
        maybe(supervisor_error, None, "live-metrics")
        return {"name": name, "metrics": metrics.summary(data), "error": None, "speed_health": self._speed_health(name),
                "helper_experts": self._helper_experts(name)}

    def models(self, fresh: bool = False) -> dict:
        """The configs and Strata's list. `fresh`: the page opened a view that shows what is on disk (Models page,
        config list, a config form): ask Strata again first. The list read before stays valid for other requests
        meanwhile (the Models page's file list does not wait for it, 2026-12-16)."""
        configs = []
        for name in self.store.names():
            try:
                cfg = self.store.load(name)
                configs.append({"name": name, "config": cfg.to_dict(), "error": None, "download": self._with_room(cfg, self._to_download(cfg))})
            except mc.ConfigError as exc:
                configs.append({"name": name, "config": None, "error": supervisor_error(exc, key=f"config-{name}")})
        catalog = self._catalog_cache.get(fresh=fresh)
        if catalog.get("error"):   # the probe could not read Strata's list (catalog.py)
            catalog = {**catalog, "error": strata_error(catalog["error"], key="catalog")}
        if catalog.get("rows"):
            catalog = {**catalog, "rows": [self._with_revision(self._hy41_on_disk(self._with_dmtp5_on_disk(r))) for r in catalog["rows"]]}
        trained = self._trained_cache.get()
        if trained and catalog.get("rows"):
            # The truth for a downloaded model is its file's header; the catalog's figure stays for the others.
            rows = [{**r, "trained_context": trained.get(str(r.get("folder") or "").lower())} for r in catalog["rows"]]
            catalog = {**catalog, "rows": rows}
        return {"configs": configs, "invalid_files": self.store.invalid_files(),
                "installed": self._models_cache.get(), "catalog": catalog}

    def _hy41_on_disk(self, row: dict) -> dict:
        """Whether a Hy4.1-Flash build is on disk, by its two model files: Strata (0.2.43) goes by a run config, and
        `strata launch` writes that under the name of Q4_K_M whichever build it starts (runner.py ensure_model())."""
        if not row.get("hy41") or self.strata_models_dir is None:
            return row
        folder = self.strata_models_dir / mc.HY4
        shards = [str(f["name"]) for f in (row.get("files") or [])[:2]]
        return {**row, "installed": bool(shards) and all((folder / n).is_file() and not (folder / f"{n}.part").exists()
                                                         for n in shards)}

    def _with_dmtp5_on_disk(self, row: dict) -> dict:
        """NemoChonk-Nano-95B-A7B: whether its DMTP5 drafter file is in the family folder (dmtp5_on_disk). Setup writes
        it into the run config, so an installed build with the file drafts with Strata's choice, and one without it
        (set up by Strata 0.2.35) starts without it until `--mtp on` (nemochonk_family.DRAFT_NOT_DOWNLOADED_WORDS).
        Other rows unchanged."""
        dmtp5 = (row.get("option_files") or {}).get("dmtp5") if row.get("native") == "nemochonk" else None
        if not isinstance(dmtp5, dict) or not dmtp5.get("name") or self.strata_models_dir is None or not row.get("folder"):
            return row
        try:
            on_disk = (self.strata_models_dir / str(row["folder"]) / str(dmtp5["name"])).is_file()
        except OSError:
            return row
        return {**row, "dmtp5_on_disk": on_disk}

    def _older_shard(self, row: dict) -> Path | None:
        """The shard 1 on disk of an Unsloth build of Qwen4 when its maker has published a newer one (catalog
        `shard1_pins`, Strata 0.2.46), else None. Not asked: the row's `installed`. Strata says that only while the build
        has run settings, and the start checks remove those when a new image brings another engine (host/startup.py)."""
        pins = row.get("shard1_pins")
        if not pins or not pins.get("newer") or self.strata_models_dir is None:
            return None
        path = self.strata_models_dir / str(row.get("folder") or "") / str(pins["file"])
        return path if model_files.older_revision(path, pins["pins"]) else None

    def _with_revision(self, row: dict) -> dict:
        """`update` for such a build: Strata uses the older file and does not mark it. Other rows unchanged."""
        return {**row, "update": True} if self._older_shard(row) else row

    def model_files(self) -> dict:
        """The Models page: Strata's downloads and the own GGUF folders with their sizes."""
        if self.strata_models_dir is None:
            return {"strata": [], "own": [], "error": supervisor_error("The data folder is not known.", key="model-files")}
        found = model_files.listing(self.strata_models_dir.parent, self.models_root)
        run = self._update_run()
        if run["label"] and not run["running"] and self._catalog_after_install != run["started"]:
            # the setup changed what is installed and which files are old: read Strata's list again
            self._catalog_after_install = run["started"]
            self._catalog_cache.get(fresh=True)
        self._mark_updates(found["strata"])
        self._mark_unfinished(found["strata"])
        if run["running"] and self._running_mark is not None:
            # Strata drops the mark as soon as the newer file is on disk, while its setup still fetches the drafter or
            # checks the files: the entry keeps it (and its bar) until the run ends
            for entry in found["strata"]:
                if entry["name"] == run["label"] and not entry.get("update"):
                    entry["update"] = self._running_mark
        for entry in found["strata"]:
            if up := entry.get("update"):   # said in the question before the update: it starts only after an unload
                item = Item("update", entry["path"], up["family"], up["model"], entry["name"])
                entry["update"] = {**up, "waits": self._item_blocked(item) is not None}
        found["update_run"] = run
        return found

    def _mark_unfinished(self, entries: list[dict]) -> None:
        """`unfinished` on a build's folder (Flash-Next, Qwen3.6, Ornith: one entry for the whole folder) while its download
        is: a half file in it, or, for a build Strata does not call installed, one of its files missing (a download
        cancelled between two files). The families listed file by file have their own entries for half files."""
        rows = {str(r.get("folder") or "").lower(): r for r in self._catalog_cache.get().get("rows") or [] if not r.get("native")}
        for entry in entries:
            if entry["kind"] != "folder" or "/" in entry["name"]:
                continue
            folder, row = Path(entry["path"]), rows.get(entry["name"].lower()) or {}
            wanted = [] if row.get("installed") else [Path(f["name"]) for f in row.get("download_files") or []]
            halves = list(folder.glob("*.part*"))
            for part in (p for p in halves if p.suffix == ".part"):   # its length is soon the whole file's, with holes
                entry["size_bytes"] -= max(part.stat().st_size - model_files.part_bytes(part), 0)
            entry["unfinished"] = (bool(halves)
                                   or any(not (folder / p.name).is_file() for p in wanted if p.parent.name.lower() == entry["name"].lower()))

    def _update_run(self) -> dict:
        """The last run of Strata's setup for a newer file: which entry, whether it runs, and how it ended. Its
        output is not shown on the page (user, 2026-12-02); Strata's [X] line is the error, logged once."""
        run = self.launcher.install_state()
        if run["what"] == "download":   # a config's first download: the Downloads page has it (_downloads_state())
            return {"label": None, "started": None, "running": False, "exit_code": None, "what": None, "progress": None, "error": None}
        out = {k: run[k] for k in ("label", "started", "running", "exit_code", "what")}   # what: setup or tier
        out["progress"] = run.get("progress") if run["running"] else None
        out["error"] = maybe(strata_error, run["error"], "install")
        if run["label"] and not run["running"] and run["exit_code"] == 0:
            done = (f"Strata's update finished: {run['label']} is the v3 file now." if run.get("what") == "tier"
                    else f"The update finished: {run['label']} is the newer file now." if run.get("what") == "revision"
                    else f"Strata's setup finished: the newer file for {run['label']} is downloaded.")
            supervisor_info(done, key=f"install-done-{run['started']}")
        return out

    def _mark_updates(self, entries: list[dict]) -> None:
        """Mark the files an older Strata wrote that an installed build still uses although Strata has a newer one
        (catalog row `update`, its `old_files`; Inkling-2-Mini's 0.2.22 SQ-20 and picture reader). Such an entry gets
        `update` with the build to run Strata's setup for, and Strata's and our text about it."""
        listed = self._catalog_cache.get().get("rows") or []
        rows = [r for r in listed if r.get("update") and r.get("installed")]
        older = {str(path): r for r in listed if (path := self._older_shard(r))}
        on_disk = {e["name"] for e in entries if e["kind"] != "partial"}   # a file still downloading is not used yet

        def same_role(name: str, file: str) -> bool:
            return ("vision" in name.lower()) == ("vision" in file.lower()) and not name.startswith("dflash2.")

        for entry in entries:
            folder, _, file = entry["name"].partition("/")
            if not file:
                continue
            newer = older.get(str(entry.get("path")))
            if newer is not None and entry["kind"] == "file":
                # an Unsloth GGUF of Qwen4: same name as the newer file, Strata says nothing about it, so only our words
                text = model_files.REVISION_UPDATE_TEXT.format(gb=f"{newer['shard1_pins']['pins'][0][0] / 1e9:.1f}")
                entry["update"] = {
                    "family": newer["family"], "model": newer["model"], "vision": False, "revision": True, "strata": None,
                    "supervisor": supervisor_info(text, key=f"update-{entry['name']}")}
                continue
            tier = next((r for r in rows if isinstance(r.get("tier_update"), dict) and r["tier_update"].get("file") == file
                         and str(r.get("folder") or "").lower() == folder.lower()), None)
            if tier is not None and entry["kind"] != "partial":
                # Qwen4 Compact / Balanced on the v2 file: same name as v3, so the file itself gets the arrow
                info = tier["tier_update"]
                text = model_files.STRATA_TIER_UPDATE_TEXT.format(gb=f"{info['new_bytes'] / 1e9:.1f}")
                entry["update"] = {
                    "family": tier["family"], "model": tier["model"], "vision": False, "tier": True,
                    "strata": strata_info(f"{text} {info['hint']}" if info.get("hint") else text, key=f"update-{entry['name']}"),
                    "supervisor": supervisor_info(model_files.SUPERVISOR_TIER_UPDATE_TEXT, key=f"update-run-{entry['name']}")}
                continue
            for row in rows:
                if str(row.get("folder") or "").lower() != folder.lower() or file not in (row.get("old_files") or []):
                    continue
                current = [f["name"] for f in row.get("files") or [] if isinstance(f, dict) and same_role(f["name"], file)]
                if any(f"{folder}/{name}" in on_disk for name in current):
                    continue   # the newer file is there already; Strata uses it, the old one is unused
                entry["update"] = {
                    "family": row["family"], "model": row["model"], "vision": "vision" in file.lower(),
                    "strata": strata_info(model_files.STRATA_UPDATE_TEXT, key=f"update-{entry['name']}"),
                    "supervisor": supervisor_info(model_files.SUPERVISOR_UPDATE_TEXT, key=f"update-run-{entry['name']}")}
                break

    # ---- the download queue (web/downloads.py)

    def _row_of(self, cfg: mc.ModelConfig) -> dict | None:
        """Strata's catalog row of this config's build."""
        rows = [r for r in self._catalog_cache.get().get("rows") or [] if str(r.get("model", "")).lower() == cfg.model.lower()]
        return next((r for r in rows if r.get("family") == cfg.family), None) or (rows[0] if len(rows) == 1 and not cfg.family else None)

    def _to_download(self, cfg: mc.ModelConfig) -> dict | None:
        """What is missing on the disk for this config: {"bytes": still to download, or None when not known, "begun": is one
        of its files there half}. None when
        nothing is, for own GGUF files, and for a build Strata does not offer (any more). By the files, whole or not, not by
        their sizes: an older file of the same name that Strata still uses is there."""
        if cfg.model_path or self.strata_models_dir is None:
            return None
        row = self._row_of(cfg)
        if row is None or not row.get("folder") or row.get("offered") is False:
            return None
        paths = self._needed_paths(cfg, row)
        whole = all(map(self._is_whole, paths)) if paths else bool(row.get("installed"))
        if whole:
            return None
        size = self._size_of(cfg, self._runs_setup_again(cfg))
        # a half file, also of one fetched in parts (model_files.files_bytes())
        begun = any(q.name.startswith(p.name + ".part") for p in paths if p.parent.is_dir() for q in p.parent.glob("*.part*"))
        return {"bytes": max(size["total_bytes"] - size["bytes"], 0) if size else None, "begun": begun}

    @staticmethod
    def _is_whole(path: Path) -> bool:
        return path.is_file() and not path.with_name(path.name + ".part").exists()

    def _needed_paths(self, cfg: mc.ModelConfig, row: dict) -> list[Path]:
        """The files this config needs of Strata's download; empty when Strata's list does not name them."""
        folder = self.strata_models_dir / str(row["folder"])
        if row.get("hy41"):
            paths = [folder / str(f["name"]) for f in self._hy41_files(cfg)[1]]
        elif row.get("native") and isinstance(row.get("files"), list):
            files = [f for f in row["files"] if isinstance(f, dict) and f.get("name") and (cfg.vision != "off" or not is_picture_file(f["name"]))]
            paths = [folder / str(f["name"]) for f in _with_options(files, row, cfg)]
            old = [n for n in row.get("old_files") or [] if (folder / n).is_file()]
            # a file under the name an older Strata gave it does its job (inkling_family.model_file_in): the update arrow, not a download
            paths = [p for p in paths if p.is_file() or not any(is_picture_file(n) == is_picture_file(p.name) for n in old)
                     or p.name.lower().startswith("dflash2.")]
        elif isinstance(row.get("download_files"), list):
            paths = [self.strata_models_dir / f["name"] for f in row["download_files"] if cfg.vision != "off" or not f["vision"]]
        else:
            paths = []
        return paths

    def _build_files(self, row: dict) -> list[Path]:
        """Every file Strata lists for a build."""
        if isinstance(row.get("download_files"), list) and not row.get("native"):
            return [self.strata_models_dir / f["name"] for f in row["download_files"]]
        return [self.strata_models_dir / str(row.get("folder") or "") / str(f["name"]) for f in row.get("files") or []
                if isinstance(f, dict) and f.get("name")]

    def _option_files(self, row: dict) -> list[Path]:
        """The files a build fetches only with some options (catalog.py option_files): a drafter, another table."""
        return [self.strata_models_dir / str(row.get("folder") or "") / str(f["name"]) for f in (row.get("option_files") or {}).values()
                if isinstance(f, dict) and f.get("name")]

    def _own_files(self, row: dict) -> list[Path]:
        """The files only this build has: neither shared in its family nor with another one (picture reader, drafter)."""
        others = {p for r in self._catalog_cache.get().get("rows") or [] if (r["family"], r["model"]) != (row["family"], row["model"])
                  for p in self._build_files(r)}
        return [p for p in self._build_files(row) if p not in others]

    def _discard_download(self, item: Item) -> None:
        """Delete what a cancelled download has fetched (the person's choice; user, 2026-12-30): its half files, and the whole
        ones no other build uses. A build that was complete before, where only an extra file was missing, keeps everything
        whole, and so does one that has become complete meanwhile. For an update only the half new file goes."""
        try:
            item.freed = self._discard_update(item) if item.kind == "update" else self._discard_build(item)
        except (mc.ConfigError, model_files.FileError, OSError) as exc:
            item.error = supervisor_error(f"What was downloaded for {item.label} could not be deleted: {exc} The Models page can delete it.")
            return
        finally:
            for cache in (self._own_cache, self._trained_cache, self._catalog_cache):
                cache.invalidate()
        supervisor_info(f"Deleted what was downloaded for {item.label}: {item.freed / 1e9:.1f} GB freed.")

    def _delete_entries(self, wanted: Callable[[dict], bool]) -> int:
        data = self.strata_models_dir.parent
        entries = [e for e in model_files.listing(data, self.models_root)["strata"] if wanted(e)]
        return sum(model_files.delete(e["path"], data, self.models_root)["freed_bytes"] for e in entries)

    def _discard_build(self, item: Item) -> int:
        cfg = replace(self.store.load(item.key), family=item.family, model=item.model)
        row = self._row_of(cfg)
        if row is None or not row.get("folder") or self.strata_models_dir is None:
            return 0
        paths, own = self._needed_paths(cfg, row), self._own_files(row)
        halves = lambda e: e["kind"] == "partial" and Path(e["path"]) in paths  # noqa: E731
        # its setup has not run through, so whole files alone do not make it complete while it was the running entry
        meanwhile = not item.discard and self._to_download(cfg) is None
        if item.data.get("complete") or meanwhile or not own:
            return self._delete_entries(halves)
        folder = self.strata_models_dir / str(row["folder"])
        if not row.get("native") and all(p.parent == folder for p in own):   # a folder of its own, its pack goes with it
            mine = lambda e: Path(e["path"]) == folder  # noqa: E731
        else:
            made = {folder / str(n) for n in ((row.get("gguf_made") or {}).get("trunk"), row.get("main_made")) if n}
            mine = lambda e: Path(e["path"]) in made or Path(e["path"]) in own  # noqa: E731
        used = set()   # by another build: one a config wants, or one with a file of its own on the disk
        wanted = {(r["family"], r["model"]) for name in self.store.names() if (r := self._row_of_name(name))}
        for other in self._catalog_cache.get().get("rows") or []:
            if (other["family"], other["model"]) != (row["family"], row["model"]) and (
                    (other["family"], other["model"]) in wanted or any(p.is_file() for p in self._own_files(other))):
                # with its option files: which of them it runs with is not always in its config, so each of them stays
                used.update(self._build_files(other), self._option_files(other))
        return self._delete_entries(lambda e: halves(e) or (Path(e["path"]) not in used and (mine(e) or Path(e["path"]) in paths)))

    def _row_of_name(self, name: str) -> dict | None:
        try:
            return self._row_of(self.store.load(name))
        except mc.ConfigError:
            return None

    def _discard_update(self, item: Item) -> int:
        old = Path(item.key)
        row = next((r for r in self._catalog_cache.get().get("rows") or [] if (r["family"], r["model"]) == (item.family, item.model)), None) or {}
        freed, stage = 0, old.parent / ".v3-update"   # Qwen4's v3 file is fetched there (Strata qwen4_update.stage_dir())
        for part in stage.glob(old.name + "*") if row.get("tier_update") and stage.is_dir() else ():
            if part.is_file():
                freed += part.stat().st_blocks * 512
                part.unlink()
        new = {old, *self._build_files(row)}
        return freed + self._delete_entries(lambda e: e["kind"] == "partial" and Path(e["path"]) in new)

    def _downloads_state(self) -> dict:
        """The queue for the page, with the running entry's figures and, while there is something to do, the free space."""
        out = self.downloads.snapshot()
        out["held_back"] = self._downloads_held_back()   # for the question before a download (loadedNote() in js/model-state.js)
        running = out["running"]
        if running:
            running["progress"] = self.launcher.install_state().get("progress")
            running["count"] = None
            if running["kind"] == "download":
                try:
                    cfg = self.store.load(running["key"])
                    running["count"] = self._size_of(cfg, self._runs_setup_again(cfg))
                except mc.ConfigError:
                    pass
        # read along with a queue that has something in it, not on its own (as for a load's download bar)
        out["free_bytes"] = self._free_bytes() if running or out["waiting"] else None
        return out

    def add_download(self, body: dict) -> dict:
        """Queue the download of a saved config's build. The model is not started."""
        if not self.report.can_load:
            raise LaunchError("The start checks failed, so downloading is blocked. See the problems at the top.")
        name = body.get("config")
        if not isinstance(name, str) or name not in self.store.names():
            raise mc.ConfigError("Say which config's model to download.")
        cfg = self.store.load(name)
        missing = self._to_download(cfg)
        if missing is None:
            raise mc.ConfigError(f"There is nothing to download for {name}.")
        row = self._row_of(cfg)
        # complete already, and only an extra file is missing (pictures switched on, a drafter): cancelling must not delete the model
        own = self._own_files(row)
        complete = bool(own) and all(map(self._is_whole, own))
        item = self.downloads.add(Item("download", name, row["family"], row["model"], name, bytes=missing["bytes"], begun=missing["begun"],
                                       data={"complete": complete}))
        return {"queued": item.id}

    def change_downloads(self, action: str, body: dict) -> dict:
        """The Downloads page's buttons: move, remove, hold (one entry), cancel, retry, pause (the queue), clear."""
        if action == "pause":
            self.downloads.pause(body.get("paused") is True)
            return {}
        if action == "clear":
            self.downloads.clear()
            return {}
        def number(key: str) -> int:
            value = body.get(key)
            if not isinstance(value, int) or isinstance(value, bool):
                raise mc.ConfigError("Say which entry of the queue.")
            return value
        item_id = number("id")
        if action == "move":
            self.downloads.move(item_id, None if body.get("before") is None else number("before"))
        elif action == "remove":
            self.downloads.remove(item_id, body.get("discard") is True)
        elif action == "hold":
            self.downloads.hold(item_id, body.get("held") is True)
        elif action == "cancel":
            self.downloads.cancel(item_id, body.get("discard") is True)
        elif action == "retry":
            old = next((i for i in list(self.downloads.finished) if i.id == item_id), None)
            if old is None:
                raise mc.ConfigError("This entry is not in the list any more.")
            return self.add_download({"config": old.key}) if old.kind == "download" else self.update_model_file({"path": old.key})
        return {}

    def _family_group(self, family: str) -> str:
        """The families whose builds share files: Flash-Next's editions one group, every other family its own."""
        return family if family in mc.NATIVE_FAMILIES or family in mc.OWN_KV_FORMATS else "flash-next"

    def _model_there(self) -> str | None:
        """The name of the model that is loaded (or about to be), None once it has stopped."""
        active = self.launcher.active
        if active is None:
            return None
        if self._status_cache.get().get("state") == "stopped" and self._status_cache.get(fresh=True).get("state") == "stopped":
            return None
        return active

    def _downloads_held_back(self) -> str | None:
        """Why no download may run now, by the Settings page's section Downloads, or None. Only for the queue: a Load that has
        to download first is a deliberate click."""
        try:
            own = settings.read(self.config_dir, "downloads") if self.config_dir else settings.defaults("downloads")
        except mc.ConfigError:
            return None   # the Settings page says what is wrong with the file
        window = own["window"]
        if window["enabled"] and not settings.in_window(time.strftime("%H:%M"), window["from"], window["to"]):
            return f"waiting: downloads run from {window['from']} to {window['to']}"
        if not own["queue"]["beside_loaded_model"] and (name := self._model_there()):
            return f"waiting: {name} is loaded"
        return None

    def _item_blocked(self, item: Item) -> str | None:
        """Why this entry cannot run beside the loaded model, or None. An update replaces files, and builds of a family
        share some (user, 2026-12-30): it waits while a model of that family is loaded. A download waits for its own build."""
        if reason := self._downloads_held_back():
            return reason
        active = self._model_there()
        if active is None:
            return None
        try:
            cfg = self.store.load(active)
        except mc.ConfigError:
            return f"waiting: unload {active} first"
        row = self._row_of(cfg)
        family, model = (row["family"], row["model"]) if row else (cfg.family, cfg.model)
        same = self._family_group(family) == self._family_group(item.family)
        if item.kind == "download":
            same = same and model.lower() == item.model.lower()
        return f"waiting: unload {active} first" if same else None

    def _room_text(self, need: int) -> str | None:
        free = self._free_bytes()
        if free is None or free >= need + DOWNLOAD_RESERVE:
            return None
        return (f"not enough space: needs {need / 1e9:.1f} GB and {DOWNLOAD_RESERVE / 1e9:.0f} GB to spare, "
                f"{free / 1e9:.1f} GB are free")

    def _with_room(self, cfg: mc.ModelConfig, missing: dict | None) -> dict | None:
        """_to_download() with `no_room`: what the disk lacks for it, for the question before the download."""
        if missing is None:
            return None
        need = None if missing["bytes"] is None else missing["bytes"] + (HY41_PREPARE if mc.is_hy41(cfg) else 0)
        return {**missing, "no_room": None if need is None else self._room_text(need)}

    def _no_room(self, item: Item) -> str | None:
        """What the disk lacks for this entry, or None; also None where the size is not known. Strata's setup looks for
        itself too, with what it needs to prepare the model (setup.py disk_room_problem())."""
        if item.kind == "download":
            try:
                cfg = self.store.load(item.key)
            except mc.ConfigError:
                return None   # its start says what is wrong
            missing = self._with_room(cfg, self._to_download(cfg))
            return missing["no_room"] if missing else None
        row = next((r for r in self._catalog_cache.get().get("rows") or [] if r["family"] == item.family and r["model"] == item.model), None) or {}
        path = Path(item.key)
        if isinstance(row.get("tier_update"), dict) and row["tier_update"].get("file") == path.name:
            return self._room_text(int(row["tier_update"].get("new_bytes") or 0))
        if row.get("shard1_pins") and row["shard1_pins"]["file"] == path.name:
            # beside the old files: the new one and, where the build has a trunk view, the new view (written whole first)
            trunk = path.parent / str((row.get("gguf_made") or {}).get("trunk") or "")
            part = path.with_name(path.name + ".part")
            return self._room_text(row["shard1_pins"]["pins"][0][0] + (trunk.stat().st_size if trunk.is_file() else 0)
                                   - (model_files.part_bytes(part) if part.is_file() else 0))
        return None   # an old file of Inkling-2-Mini or Hy4.1-Flash: small, and Strata's setup looks

    def _refuse_blocked(self, item: Item) -> None:
        """Asked again under the launcher's lock, right before files are touched: a load may have come in between."""
        reason = self._item_blocked(item)
        if reason:
            raise LaunchError(reason)

    def _start_item(self, item: Item) -> None:
        if item.kind == "update":
            self._start_update(item)
            return
        cfg = replace(self.store.load(item.key), family=item.family, model=item.model)
        row = self._row_of(cfg)
        if row and row.get("installed") and (own := self._own_files(row)) and all(map(self._is_whole, own)):
            item.data["complete"] = True   # a load has completed it while this entry waited (_discard_build())
        self.launcher.install(item.label, item.family, item.model, cfg.vision != "off", what="download",
                              before=lambda: self._refuse_blocked(item), flags=mc.setup_flags(cfg))
        supervisor_info(f"Strata's setup downloads and prepares {item.family} {item.model} for {item.label}. The model is not started.")

    def _item_ended(self, item: Item, run: dict) -> None:
        if item.kind == "download":
            for cache in (self._own_cache, self._trained_cache, self._catalog_cache):   # what is on disk has changed
                cache.invalidate()
            if item.state == "done":
                supervisor_info(f"The download of {item.family} {item.model} for {item.label} has finished.")
        if item.state == "queued":   # paused, or continued again before its setup had ended
            if item.kind == "download" and item.key in self.store.names():
                item.bytes = (self._to_download(self.store.load(item.key)) or {}).get("bytes")   # what is left now
            if item.held:
                supervisor_info(f"The {item.kind} of {item.label} is paused. It goes on where it stopped.")
        elif item.state == "failed":
            item.error = strata_error(run["error"], key="install" if item.kind == "update" else None)
        elif item.state == "cancelled":
            supervisor_info(f"The {item.kind} of {item.label} was cancelled." + ("" if item.discard else " The next try goes on where it stopped."))

    def _updatable(self, path: object) -> tuple[dict, dict]:
        """The Models page's list and its entry at this path, which has a newer file."""
        found = self.model_files()
        entry = next((e for e in found.get("strata", []) if e["path"] == path), None)
        if entry is None or not entry.get("update"):
            raise mc.ConfigError("This entry has no newer file (any more). Reload the page.")
        return found, entry

    def update_model_file(self, body: dict) -> dict:
        """Queue the update of the build that uses this old file (_start_update())."""
        _, entry = self._updatable(body.get("path"))
        up = entry["update"]
        item = self.downloads.add(Item("update", entry["path"], up["family"], up["model"], entry["name"]))
        return {"updating": entry["name"], "no_room": self._no_room(item) if item.short else None}

    def _start_update(self, item: Item) -> None:
        """Run Strata's setup again for the build that uses this old file, so Strata downloads the newer one."""
        found, entry = self._updatable(item.key)
        up = entry["update"]
        guard = lambda: self._refuse_blocked(item)  # noqa: E731
        folder = entry["name"].partition("/")[0]
        if up.get("tier"):
            self.launcher.tier_update(entry["name"], up["family"], up["model"], before=guard)
            supervisor_info(f"Running Strata's strata models update for {up['family']} {up['model']} to get the v3 file.")
        elif up.get("revision"):
            vision = any(e["kind"] == "file" and e["name"].startswith(folder + "/") and is_picture_file(e["name"]) for e in found["strata"])
            self._update_revision(entry, up, vision, guard)
        else:
            vision = up["vision"] or any(e["name"].startswith(folder + "/") and "vision" in e["name"].lower() for e in found["strata"])
            self.launcher.install(entry["name"], up["family"], up["model"], vision, before=guard)
            supervisor_info(f"Running Strata's setup for {up['family']} {up['model']} to get the newer file of {entry['name']}.")
        self._running_mark = up

    def _update_revision(self, entry: dict, up: dict, vision: bool, guard: Callable[[], None]) -> None:
        """Get the newer file of an Unsloth GGUF of Qwen4. Setup keeps an older one it finds, so the file is set aside
        under another name while setup downloads the new one; when setup has ended, the old one is deleted, or comes
        back if the new one is not there whole and checked. Setup itself makes the build's trunk view again (it knows
        its source by the SHA-256)."""
        path = Path(entry["path"])

        def begin() -> None:
            guard()
            model_files.set_aside(path)

        def settle() -> None:
            try:
                if model_files.settle_aside(path) == "restored":
                    supervisor_info(f"The update did not finish: {entry['name']} is the old file again and keeps working.")
            except OSError as exc:
                supervisor_error(f"The old file of {entry['name']} could not be put back or deleted ({exc}). "
                                 "The next start of the container tries again.")

        self.launcher.install(entry["name"], up["family"], up["model"], vision, what="revision",
                              before=begin, after=settle)
        supervisor_info(f"Running Strata's setup for {up['family']} {up['model']} to get the newer file of {entry['name']}.")

    def delete_model_file(self, body: dict) -> dict:
        """Delete one entry of the Models page. Refused while a model is loaded, loading or unloading."""
        if self.strata_models_dir is None:
            raise mc.ConfigError("The data folder is not known.")
        if self.launcher.active or self.launcher.busy or self.launcher.launch_running():
            raise LaunchError("A model is loaded or loading. Unload it first, so no file in use is deleted.")
        if self.launcher.install_running():
            raise LaunchError("Strata is downloading model files. Wait until it has finished, or cancel it on the Downloads page.")
        path = body.get("path")
        if not isinstance(path, str) or not path:
            raise mc.ConfigError("Say which entry to delete.")
        try:
            result = model_files.delete(path, self.strata_models_dir.parent, self.models_root)
        except model_files.FileError as exc:
            raise mc.ConfigError(str(exc)) from None
        if path in {str(self.strata_models_dir.parent / d) for d in model_files.PARKED_DIRS.values()}:   # no model changed: Strata's list stays
            return result
        for cache in (self._own_cache, self._trained_cache, self._catalog_cache):   # "on disk" and the folder list change
            cache.invalidate()
        return result

    def own_models(self) -> dict:
        """The folders under /models for the form's GGUF list. Read again at most every 10 s."""
        found = self._own_cache.get()
        if found.get("error"):   # /models itself cannot be read; a folder's own reason stays a plain hint
            return {**found, "error": supervisor_error(found["error"], key="own-models")}
        return found

    def identify_own_model(self, body: dict) -> dict:
        """Ask Strata which model the files in one /models folder are (own_models.identify).

        Only a folder the list offers. One question at a time; the answer is kept until the folder's files change.
        """
        path = body.get("path")
        folders = {f["path"]: f for f in (self._own_cache.get().get("folders") or [])}
        if not isinstance(path, str) or path not in folders:
            raise mc.ConfigError("Choose a folder from the list.")
        folder = Path(path)
        with self._identify_lock:
            key = own_models.folder_key(folder)
            kept = self._identified.get(path)
            if kept and kept[0] == key:
                return kept[1]
            answer = own_models.identify(self.strata_bin, folder, self.runner)
            if not answer["ok"] and answer.get("message"):   # Strata's refusal, or why Strata gave no answer
                answer = {**answer, "message": strata_error(answer["message"])}
            if answer["ok"] or answer["code"] not in (-1, None):   # a timeout or a crash is asked again
                self._identified[path] = (key, answer)
            return answer

    def _redact(self, lines: list[str]) -> list[str]:
        key = self.report.api_key or ""
        out = []
        for line in lines:
            if key:
                line = line.replace(key, "••••••••")
            out.append(KEY_LINE.sub(r"\1(hidden, use the API key button)", ANSI.sub("", line)))
        return out

    def logs(self) -> dict:
        """The Logs page: supervisor lines, the last launch and the engine log of the active model."""
        active = self.launcher.active
        engine = logbuf.tail(self.engine_log_dir / f"{active}.engine.log") if active else []
        # "launch": the last output of Strata, a model's launch or its setup for a newer file (Models page)
        return {"supervisor": self._redact(logbuf.lines()[-400:]), "launch": self._redact(self.launcher.output()[-400:]),
                "launch_label": self.launcher.output_label, "engine": self._redact(engine), "model": active}

    def model_logs(self, name: str) -> dict | None:
        """One model: its last launch output (this container run) and its engine log file, also when not loaded.

        The engine log of a model that is not active is from an earlier run, so its time is returned too.
        None if the UI knows nothing about this name.
        """
        path = self.engine_log_dir / f"{name}.engine.log"
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = None
        launch = self.launcher.output(name)
        if mtime is None and not launch and name not in self.store.names():
            return None
        return {"model": name, "active": self.launcher.active == name, "launch": self._redact(launch[-400:]),
                "engine": self._redact(logbuf.tail(path)) if mtime is not None else [], "engine_mtime": mtime,
                "memory": memory_report(path) if mtime is not None else None}

    # ---- change

    def config_installed(self, name: str) -> bool:
        """The config's model is on disk: its own file, or Strata's catalog lists the build as installed."""
        try:
            cfg = self.store.load(name)
        except mc.ConfigError:
            return False
        if cfg.model_path:
            return Path(cfg.model_path).exists()
        rows = self._catalog_cache.get().get("rows") or []
        return any(r.get("installed") and str(r.get("model", "")).lower() == cfg.model.lower()
                   and (not cfg.family or r.get("family") == cfg.family) for r in rows)

    def _check_budget(self, cfg: mc.ModelConfig) -> None:
        """The RAM budget may be at most the RAM plus swap this container has (DESIGN.md, section 4)."""
        if cfg.ram_mode != "budget":
            return
        limits = memory.memory_limits(self.cgroup_dir, self.meminfo)
        if limits.get("ram_bytes") is None:
            return  # unknown: nothing to compare against
        total_gib = (limits["ram_bytes"] + (limits.get("swap_bytes") or 0)) // GIB
        if cfg.ram_budget_gib > total_gib:
            raise mc.ConfigError(f"The RAM budget can be at most {total_gib} GiB, the RAM plus swap this container has.")

    def save(self, name: str, body: dict) -> dict:
        cfg = mc.from_dict(body, self.store._roots)
        self._check_budget(cfg)
        self.store.save(name, cfg)
        return {"saved": name}

    @staticmethod
    def _text_of(body: dict) -> str:
        text = body.get("text")
        if not isinstance(text, str):
            raise mc.ConfigError("Send the file's text.")
        return text if text.endswith("\n") or not text else text + "\n"

    @staticmethod
    def _fault(read: Callable[[], object]) -> str | None:
        """Why a file cannot be used, for the editor; None when it can."""
        try:
            read()
        except mc.ConfigError as exc:
            return supervisor_error(str(exc), key="toml-view")
        return None

    def config_toml(self, name: str) -> dict:
        """A config's file as text, for the TOML View of its Settings tab."""
        return {"text": self.store.read_text(name), "file": str(self.store.path_of(name)), "error": self._fault(lambda: self.store.load(name))}

    def save_config_toml(self, name: str, body: dict) -> dict:
        """Write a config's file as the person typed it, comments too, after the same checks as the form's. For a config
        that exists; a new one is made in the form."""
        text = self._text_of(body)
        if name not in self.store.names():
            raise mc.ConfigError(f"There are no settings for {name}.")
        self._check_budget(self.store.parse(text))
        self.store.write_text(name, text)
        return {"saved": name}

    def rename(self, name: str, body: dict) -> dict:
        """Rename a config, and save the form's settings with it (`config`). Its place in the dashboard's groups stays.
        Not while it is the loaded model: Strata's running profile carries the name. Its logs take the new name, Strata's
        other files of the old one go (user, 2026-12-23)."""
        new_name = body.get("to")
        if not isinstance(new_name, str):
            raise mc.ConfigError("Say the new name.")
        if self.launcher.active == name:
            raise mc.ConfigError(f"{name} is the loaded model. Unload it before renaming it.")
        if self.store.path_of(new_name).exists():
            raise mc.ConfigError(f"Settings named {new_name} already exist.")
        if body.get("config") is not None:
            self.store.path_of(name)
            if name not in self.store.names():
                raise mc.ConfigError(f"There are no settings for {name}.")
            self.save(name, body["config"])
        self.store.rename(name, new_name)
        self.launcher.rename_output(name, new_name)
        self.downloads.rename_config(name, new_name)
        if self.config_dir:
            dashboard_groups.rename_config(self.config_dir, name, new_name, self.owner)
        self._rename_strata_files(name, new_name)
        return {"renamed": name, "to": new_name}

    def _strata_logs(self, name: str) -> list[Path]:
        """The logs Strata keeps under a config's name: the engine log (with its .1, _rotate_engine_log) and the two
        runtime logs (runtime.py, rotated to .1 at 10 MB). The same order for every name."""
        logs = [self.engine_log_dir / f"{name}{end}" for end in (".engine.log", ".engine.log.1")]
        if self.data_dir:
            runtime = self.data_dir / "state" / "strata" / "runtime"
            logs += [runtime / f"{profile_of(name)}{end}" for end in (".server.log", ".server.log.1", ".host.log", ".host.log.1")]
        return logs

    def _strata_files(self, name: str) -> list[Path]:
        """What else `strata launch` writes under a config's name, and writes again at the next load: preset, run config,
        choices, and the profile launch-<name> with its history and lock file (profiles.py; the name is inside too)."""
        files = [self.engine_log_dir / f"{name}{end}" for end in (".json", ".choices.json")]
        if self.data_dir:
            strata, profile = self.data_dir / "config" / "strata", profile_of(name)
            files += [strata / "launch-presets" / f"{name}.json", strata / "profiles" / f"{profile}.json",
                      strata / "profiles" / f".{profile}.lock", strata / "profiles" / ".history" / profile]
        return files

    def _remove_strata_files(self, name: str, paths: list[Path]) -> None:
        """Strata (0.2.40) never cleans these up itself. A file that cannot be removed is only logged: the rename or
        delete itself is done."""
        for path in paths:
            try:
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
                else:
                    path.unlink(missing_ok=True)
            except OSError as exc:
                logbuf.log("[!]", f"Could not remove {path} of {name}: {exc}")

    def _rename_strata_files(self, name: str, new_name: str) -> None:
        """The logs move to the new name, so the Logs page and the memory figures stay; the rest is removed."""
        for path, target in zip(self._strata_logs(name), self._strata_logs(new_name)):
            try:
                os.replace(path, target)   # a log already there is left over from an older config of that name
            except FileNotFoundError:
                pass
            except OSError as exc:
                logbuf.log("[!]", f"Could not rename {path} after renaming {name}: {exc}")
        self._remove_strata_files(name, self._strata_files(name))

    def delete(self, name: str) -> dict:
        """Delete a config and everything Strata keeps under its name, logs too (user, 2026-12-23). The model files stay."""
        if self.launcher.active == name:
            raise mc.ConfigError(f"{name} is the loaded model. Unload it first.")
        self.store.delete(name)
        self.launcher.forget_output(name)
        self.downloads.forget_config(name)
        if self.config_dir:
            dashboard_groups.forget_config(self.config_dir, name, self.owner)   # its group stays, also when empty
        self._remove_strata_files(name, self._strata_logs(name) + self._strata_files(name))
        return {"deleted": name}

    def dashboard_groups(self) -> dict:
        """The dashboard's own groups (web/dashboard_groups.py); a file that cannot be read is an error to show."""
        if not self.config_dir:
            return {"groups": [], "error": None}
        try:
            return {"groups": dashboard_groups.read(self.config_dir), "error": None}
        except mc.ConfigError as exc:
            return {"groups": [], "error": supervisor_error(str(exc), key="dashboard-groups")}

    def save_dashboard_groups(self, body: dict) -> dict:
        """The page sends the whole list after each change (new, rename, delete, move)."""
        if not self.config_dir:
            raise mc.ConfigError("The config folder is not known.")
        return {"groups": dashboard_groups.write(self.config_dir, body.get("groups"), self.owner)}

    def settings(self) -> dict:
        """The supervisor's own settings (web/settings.py), one entry per section; a file that cannot be read gives its
        section's defaults and an error."""
        out, errors = {}, []
        for section in settings.FILES:
            try:
                out[section] = settings.read(self.config_dir, section) if self.config_dir else settings.defaults(section)
            except mc.ConfigError as exc:
                out[section] = settings.defaults(section)
                errors.append(supervisor_error(str(exc), key=f"settings-{section}"))
        return {"settings": out, "errors": errors}

    def settings_page(self) -> dict:
        """The settings and what the page offers to choose from."""
        return {**self.settings(), "disks": self.disk_load.list(), "clock": {"time": time.strftime("%H:%M"), "zone": time.strftime("%Z")}}

    def save_settings(self, body: dict) -> dict:
        """The page sends the sections it changed, e.g. {"disks": {"monitor": {"ids": [...]}}}."""
        if not self.config_dir:
            raise mc.ConfigError("The config folder is not known.")
        unknown = [s for s in body if s not in settings.FILES]
        if unknown:
            raise mc.ConfigError(f"Unknown settings: {', '.join(unknown)}.")
        return {"settings": {s: settings.write(self.config_dir, s, body[s], self.owner) for s in body}}

    def settings_toml(self, name: str) -> dict:
        """A file of the supervisor's settings as text, for the Settings page's TOML View: a section, or the config groups."""
        if not self.config_dir:
            raise mc.ConfigError("The config folder is not known.")
        groups = name == GROUPS_FILE
        file = dashboard_groups.path_of(self.config_dir) if groups else settings.path_of(self.config_dir, name)
        text = dashboard_groups.read_text(self.config_dir) if groups else settings.read_text(self.config_dir, name)
        return {"text": text, "file": str(file),
                "error": self._fault(lambda: dashboard_groups.read(self.config_dir) if groups else settings.read(self.config_dir, name))}

    def save_settings_toml(self, name: str, body: dict) -> dict:
        if not self.config_dir:
            raise mc.ConfigError("The config folder is not known.")
        text = self._text_of(body)
        if name == GROUPS_FILE:
            dashboard_groups.write_text(self.config_dir, text, self.owner)
        else:
            settings.write_text(self.config_dir, name, text, self.owner)
        return {"saved": name}

    def plan(self, name: str, body: dict | None = None) -> dict:
        """Strata's plan for saved settings, or for the form's unsaved settings when `body` is given."""
        cfg = mc.from_dict(body, self.store._roots) if body else self.store.load(name)
        cfg, setup_flags = self._hy41_launch(cfg)
        if setup_flags is not None:
            files = self._hy41_files(cfg)[1]
            have = model_files.files_bytes(Path(cfg.model_path).parent, [str(f["name"]) for f in files])   # half a download counts
            gb = max(0, sum(f.get("bytes") or 0 for f in files) - have) / 1e9
            return {"exit_code": None, "plan": None, "info": supervisor_info(
                f"Strata plans {cfg.family} {cfg.model} from its files, so its plan works after the download. "
                f"Still to download: {gb:.1f} GB; Strata's setup also wants about 40 GB of free space to prepare the model.")}
        code, stdout = self.launcher.plan(name, mc.to_flags(cfg, self.report.backend), mc.preset_extra(cfg))
        data = commands.first_json(stdout)
        if isinstance(data, dict):
            err = data.get("error")
            if data.get("ok") is False and isinstance(err, dict) and err.get("message"):   # Strata refused the plan
                data = {**data, "error": {**err, "message": strata_error(err["message"])}}
            return {"exit_code": code, "plan": data}
        return {"exit_code": code, "plan": None,
                "text": strata_error(stdout.strip()[-4000:] or f"strata launch --plan ended with exit code {code}.")}

    def _launch_note(self, line: str, family: str) -> str | None:
        """Our words under a line of `strata launch`; logged once per load, although Strata writes the line twice."""
        note = launch_notes.explain(line, family)
        return supervisor_info(note, "launch-note") if note else None

    def load(self, name: str) -> dict:
        if not self.report.can_load:
            raise LaunchError("The start checks failed, so loading is blocked. See the problems at the top.")
        cfg = self.store.load(name)
        run_cfg, setup_flags = self._hy41_launch(cfg)
        self.unload_result = self.unload_error = None
        set_up_again = self._runs_setup_again(cfg)
        maybe(supervisor_info, None, "launch-note")   # a new load logs its note again
        self.launcher.start(name, mc.to_flags(run_cfg, self.report.backend), setup_flags=setup_flags, extra=mc.preset_extra(run_cfg),
                            pick=launch_notes.dropped_line, before=lambda: self._before_load(name, cfg),
                            explain=lambda line: self._launch_note(line, cfg.family if cfg.family != mc.HY4 or mc.is_hy41(cfg) else ""))
        if setup_flags is not None:
            supervisor_info(f"Strata's setup downloads and prepares {cfg.family} {cfg.model} first, then the model starts.")
        self._set_up_again = set_up_again
        self._status_cache.get(fresh=True)
        return {"loading": name}

    def _before_load(self, name: str, cfg: mc.ModelConfig) -> None:
        self._rotate_engine_log(name)
        if cfg.family == "inkling-2-mini" and cfg.vision != "off":
            state_fixes.let_inkling_read_pictures(cfg.model)

    def _rotate_engine_log(self, name: str) -> None:
        """Before a load: an engine log over ENGINE_LOG_MAX_BYTES becomes `.1` (an older `.1` goes) and the engine starts
        a new one. Strata only appends to it (serve/appendlog.py). At the load, not at the unload, so the last run's log
        and memory figures stay on the pages, and a crash is covered too (user, 2026-12-23)."""
        path = self.engine_log_dir / f"{name}.engine.log"
        try:
            if path.stat().st_size > ENGINE_LOG_MAX_BYTES:
                os.replace(path, path.with_name(path.name + ".1"))
        except FileNotFoundError:
            pass
        except OSError as exc:
            logbuf.log("[!]", f"Could not rotate {path}: {exc}")

    def unload(self) -> dict:
        if self.launcher.active is None:
            raise LaunchError("No model was started by this UI.")
        if self.launcher.busy:
            raise LaunchError("An unload is already in progress.")
        self.unload_result = self.unload_error = None

        def work() -> None:
            try:
                result = self.launcher.unload()
                error = strata_error(result.error) if result.error else None
                if not result.unloaded:
                    strata_error(f"Unload did not finish: the model is {result.state}. A new model can be loaded only after it is stopped.")
                self.unload_result = {"state": result.state, "error": error}
            except LaunchError as exc:
                self.unload_error = supervisor_error(exc)
            self._status_cache.get(fresh=True)

        threading.Thread(target=work, daemon=True).start()
        return {"unloading": self.launcher.active}

    def changelog(self) -> dict:
        """All sections of CHANGELOG.md, and the ones to show once after an update (changelog.py)."""
        current = versions()["supervisor"]
        try:
            entries = changelog.parse(self.changelog_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            entries = []
        seen = changelog.read_seen(self.config_dir) if self.config_dir else None
        new = changelog.unseen(entries, current, seen) if self.config_dir else []
        return {"current": current, "entries": entries, "unseen": [e["version"] for e in new]}

    def changelog_seen(self) -> dict:
        """The popup was closed: remember the current version, so it does not come back."""
        current = versions()["supervisor"]
        if not self.config_dir or not changelog.is_release(current):
            return {"seen": None}
        changelog.write_seen(self.config_dir, current, self.owner)
        return {"seen": current}

    def api_key(self) -> dict:
        return {"api_key": self.report.api_key}
