"""Supervisor entry point: start checks, API-port placeholder, launch control and the web UI.

Nothing is loaded at container start (IMPLEMENTATION.md, "Goals and scope"). On SIGTERM the launch control
stops everything within its budget, well under Unraid's DOCKER_TIMEOUT of 10 s.
"""

from __future__ import annotations

import os
import signal
import sys
import threading
import time
from pathlib import Path

from . import migrations
from .core.commands import run_command
from .core.logbuf import log  # printed and kept for the web UI's Logs page
from .core.messages import supervisor_error, supervisor_info
from .core.ownership import Owner, owner_from_env
from .host.gpus import source_for_backend
from .host.startup import Paths, Report, run_checks
from .strata import model_config, model_files, upstream
from .strata.launcher import Launcher
from .strata.placeholder import Placeholder
from .strata.scheduler import OnDemand
from .web import api, changelog, server

PYTHON_BIN = Path("/opt/strata/terminal/python/bin/python3")


def print_report(report: Report) -> None:
    for note in report.current_notes():
        log("[i]", note)
    for warning in report.warnings:
        log("[!]", warning)
    # Tagged once here: the page shows the same list (status "checks.errors"), and supervisor_error logs it.
    report.errors[:] = [supervisor_error(error, key=f"start-check-{i}") for i, error in enumerate(report.errors)]
    if report.memory_limit_bytes is not None:
        log("[i]", f"Container RAM limit: {report.memory_limit_bytes / 1024**3:.1f} GiB.")
    if report.can_load:
        log("[i]", f"Start checks passed (backend {report.backend}).")
    else:
        supervisor_error("Start checks failed: loading a model stays blocked until this is fixed and the container is restarted.")


def print_gpus(backend: str | None) -> None:
    source = source_for_backend(backend, run_command)
    if source is None:
        log("[!]", f"No card query for backend {backend!r}.")
        return
    result = source.query()
    if result.error:
        supervisor_error(result.error, key="gpu-query")
    for gpu in result.gpus:
        vram = f"{gpu.vram_used_mib}/{gpu.vram_total_mib} MiB used" if gpu.vram_total_mib is not None else "VRAM unknown"
        log("[i]", f"Card {gpu.index}: {gpu.name} ({gpu.pci_bus_id}), {vram}.")


def main(paths: Paths | None = None, python_bin: Path = PYTHON_BIN) -> int:
    """`paths` and `python_bin` are only changed by the local dev run (test/python/dev_run.py)."""
    env = dict(os.environ)
    paths = paths or Paths()
    try:
        owner = owner_from_env(env)
    except ValueError:
        owner = Owner(99, 100)  # the start checks report it
    migrations.run(paths.config, owner)   # first of all (user, 2027-01-02)
    report = run_checks(paths, env)
    print_report(report)
    print_gpus(report.backend)

    try:   # before anything can load: an update of a model file that a stop of the container cut off (model_files.py)
        for path, result in model_files.settle_all(paths.data / "Strata-data" / "models"):
            supervisor_info(f"The update of {path.name} was cut off: " + (
                "the old file is back and keeps working." if result == "restored" else "the newer file was complete and is in place."))
    except OSError as exc:
        supervisor_error(f"An update of a model file that was cut off could not be cleaned up ({exc}).")

    placeholder = Placeholder(report.port)
    if not placeholder.hold():
        supervisor_error(f"{placeholder.error} The API port placeholder is not running.")
    launch_control = Launcher(paths.strata_bin, port=report.port, data_dir=paths.data / "Strata-data",
                              api_key=report.api_key, placeholder=placeholder)
    # Own GGUF files: inside /data, or a folder mounted read-only at /models as Strata's DOCKER.md suggests.
    store = model_config.ConfigStore(paths.models_config, owner, model_path_roots=(paths.data, Path("/models")))
    on_demand = None
    if report.on_demand:
        on_demand = OnDemand(
            launch_control,
            flags_for=lambda name: model_config.to_flags(store.load(name)),
            fetch_activity=lambda: upstream.get_json(report.port, report.api_key, "/v1/status", timeout_s=2.0),
            keep_alive_s=report.keep_alive_s,
            idle_unload=report.idle_unload,
            load_timeout_s=report.load_timeout_s,
            max_queue=report.max_queue,
        )
    app = api.AppState(
        report=report,
        launcher=launch_control,
        placeholder=placeholder,
        store=store,
        on_demand=on_demand,
        gpu_source=source_for_backend(report.backend, run_command),
        strata_bin=paths.strata_bin,
        python_bin=python_bin,
        engine_log_dir=paths.data / "state" / "strata" / "launch",
        data_dir=paths.data,
        strata_models_dir=paths.data / "Strata-data" / "models",
        allowed_hosts=server.parse_allowed_hosts(env.get("ALLOWED_HOSTS", "")),
        test_system=env.get("TEST_SYSTEM", "").strip().lower() == "true",
        config_dir=paths.config,
        owner=owner,
    )
    changelog.mark_fresh_install(paths.config, api.versions(env)["supervisor"], bool(app.store.names()), owner)
    try:
        http_server = server.make_server(app, report.ui_port, api_port=report.port)
    except OSError as exc:
        supervisor_error(f"The web UI cannot listen on port {report.ui_port} ({exc}). Set UI_PORT to a free port.")
        placeholder.release()
        return 1
    threading.Thread(target=app.downloads.run_forever, daemon=True).start()
    threading.Thread(target=http_server.serve_forever, kwargs={"poll_interval": 0.5}, daemon=True).start()
    if on_demand is not None:
        on_demand.start()
    # Container ports: which host ports Docker maps to them is not visible from inside (USER-GUIDE, "One port or two").
    log("[i]", f"Port {report.ui_port}: web UI, and the API under /v1, passed on to Strata on port {report.port} "
               "(one host port is enough).")
    log("[i]", f"Port {report.port}: Strata's own API. Clients reach it directly only if a host port is mapped to it "
               "(two ports). No model is loaded, so the placeholder answers there with 503.")

    # The handler only sets a flag. No signal mask, because child processes would inherit it and
    # `strata launch` must see SIGINT (IMPLEMENTATION.md, 5.4). Short sleeps: after SIGTERM the 8 s stop
    # budget must start at once (DOCKER_TIMEOUT is 10 s).
    stopping: list[int] = []

    def on_signal(signum: int, _frame: object) -> None:
        stopping.append(signum)

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    ticks = 0
    while not stopping:
        time.sleep(0.2)
        ticks += 1
        if ticks % 5 == 0:
            launch_control.tick()
    log("[i]", f"Got {signal.Signals(stopping[0]).name}, shutting down.")
    if on_demand is not None:
        on_demand.shutdown()
    launch_control.shutdown()
    placeholder.release()
    http_server.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
