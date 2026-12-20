"""On-demand loading and idle unload, the way Ollama does them (ON_DEMAND=1; IMPLEMENTATION.md, section 16).

One model is loaded at a time, as the supervisor always had it. A request for a configured model that is not
loaded waits in a queue while the model loads; a request for the loaded model goes straight through. Each
request holds a lease on the loaded model until its answer is complete (for a stream, until the connection
ends). When no lease is held, the model is unloaded after the keep-alive time (KEEP_ALIVE), and a new request
cancels that timer. A model is never unloaded under a lease, and a swap waits for the leases to end, as in
Ollama's scheduler (server/sched.go). Requests for the loaded model that arrive while a swap waits queue behind
the swap, so a steady stream for one model cannot starve another.

Everything shared is guarded by one condition variable. A single worker thread starts, waits for and stops
models; it never holds the lock while it calls the launcher, and the launcher never calls back into this module.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from typing import Callable, Protocol

from ..core.logbuf import log
from ..core.messages import strata_error, supervisor_error
from .launcher import LaunchError, RuntimeStatus

FOREVER = float("inf")
DEFAULT_KEEP_ALIVE_S = 300.0
DEFAULT_LOAD_TIMEOUT_S = 300.0
DEFAULT_MAX_QUEUE = 512
POLL_S = 1.0          # the monitor's tick, and the pause between readiness checks of a load
DRAIN_WAIT_S = 1.0    # the worker's wait for the leases of the loaded model to end
WAIT_TICK_S = 0.5     # a waiting request checks its deadline and whether its client is still there
UNLOAD_RETRY_S = 30.0
READY_POLLS_AFTER_EXIT = 5  # readiness checks of a model the UI loaded, after its launch has ended

_UNIT_S = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}
_PART = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s)")


def parse_duration(value: object) -> float:
    """Ollama's keep_alive: a Go duration ("5m", "1h30m", "90s") or a number of seconds. Negative means forever."""
    if value is None or isinstance(value, bool):
        raise ValueError(f"{value!r} is not a duration")
    if isinstance(value, (int, float)):
        seconds = float(value)
    else:
        text = str(value).strip()
        sign = -1.0 if text.startswith("-") else 1.0
        body = text.lstrip("+-")
        if re.fullmatch(r"\d+(?:\.\d+)?", body):
            seconds = sign * float(body)
        else:
            parts = _PART.findall(body)
            if not body or "".join(number + unit for number, unit in parts) != body:
                raise ValueError(f"{value!r} is not a duration such as 5m, 1h30m or 300")
            seconds = sign * sum(float(number) * _UNIT_S[unit] for number, unit in parts)
    if seconds != seconds:  # NaN
        raise ValueError(f"{value!r} is not a duration")
    return FOREVER if seconds < 0 else seconds


def human(seconds: float) -> str:
    if seconds == FOREVER:
        return "never"
    if seconds >= 3600 and seconds % 3600 == 0:
        return f"{int(seconds // 3600)}h"
    if seconds >= 60 and seconds % 60 == 0:
        return f"{int(seconds // 60)}m"
    return f"{seconds:g}s"


class OnDemandError(Exception):
    """A request the scheduler refuses. `status` and `code` are what the API answers with."""

    status = 503
    code = "server_busy"


class NotFound(OnDemandError):
    status = 404
    code = "model_not_found"


class NotDownloaded(OnDemandError):
    status = 404
    code = "model_not_downloaded"


class LoadBlocked(OnDemandError):
    status = 503
    code = "load_blocked"


class Busy(OnDemandError):
    status = 503
    code = "server_busy"


class ShuttingDown(OnDemandError):
    status = 503
    code = "shutting_down"


class LoadFailed(OnDemandError):
    status = 502
    code = "model_load_failed"


class LoadTimeout(OnDemandError):
    status = 504
    code = "model_load_timeout"


class Cancelled(OnDemandError):
    """The client went away while it waited. Nothing is answered."""

    status = 499
    code = "client_closed"


class Lease:
    """A request's hold on the loaded model. Given back with OnDemand.release()."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.released = False


class Loader(Protocol):
    """The part of the launcher this module uses (strata/launcher.py)."""

    @property
    def active(self) -> str | None: ...

    @property
    def busy(self) -> bool: ...

    def start(self, name: str, model_flags: list[str]) -> None: ...

    def status(self, name: str) -> RuntimeStatus: ...

    def launch_error(self, name: str) -> str | None: ...

    def launch_running(self) -> bool: ...

    def unload(self) -> RuntimeStatus: ...


@dataclass
class _Ticket:
    name: str
    keep_alive_s: float
    preload: bool            # a load without a request behind it (POST /models/load)
    granted: bool = False
    error: Exception | None = None


def _info(message: str) -> None:
    log("[i]", message)


def _never() -> bool:
    return False


def _seconds_or_none(seconds: float) -> float | None:
    return None if seconds == FOREVER else seconds


class OnDemand:
    def __init__(
        self,
        loader: Loader,
        *,
        flags_for: Callable[[str], list[str]],
        fetch_activity: Callable[[], dict | None] = lambda: None,
        keep_alive_s: float = DEFAULT_KEEP_ALIVE_S,
        idle_unload: bool = True,
        load_timeout_s: float = DEFAULT_LOAD_TIMEOUT_S,
        max_queue: int = DEFAULT_MAX_QUEUE,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
        poll_s: float = POLL_S,
        say: Callable[[str], None] = _info,
    ) -> None:
        """`flags_for(name)` gives the launch flags of a configured model. `fetch_activity()` gives Strata's
        /v1/status (or None): a client that talks to Strata's own port keeps the model in use."""
        self._loader = loader
        self._flags_for = flags_for
        self._fetch_activity = fetch_activity
        self._keep_alive_default = keep_alive_s
        self._idle_unload = idle_unload
        self._load_timeout_s = load_timeout_s
        self._max_queue = max_queue
        self._clock = clock
        self._wall = wall
        self._poll_s = poll_s
        self._say = say
        self._cond = threading.Condition()
        self._queue: list[_Ticket] = []
        self._leases = 0
        self._active: str | None = None      # the model that is loaded or loading
        self._ready = False                  # Strata answers for `_active`
        self._dirty = False                  # `_active` must be unloaded before the next start
        self._unload_requested = False       # DELETE-like request: unload as soon as no lease is held
        self._unloading = False
        self._session_s = keep_alive_s       # keep-alive of the last request (Ollama: the last one wins)
        self._ready_checks = 0               # readiness checks left for a model the UI loaded
        self._expires_at: float | None = None
        self._retry_at = float("-inf")
        self._unload_error: str | None = None
        self._last_error: dict[str, str] = {}
        self._worker: threading.Thread | None = None
        self._stopping = False
        self._monitor: threading.Thread | None = None
        self._monitor_stop = threading.Event()

    # ---- requests

    def acquire(self, name: str, keep_alive_s: float | None = None, cancelled: Callable[[], bool] = _never) -> Lease:
        """Wait until `name` serves, then hold it. Raises an OnDemandError when it cannot."""
        ticket = self._enqueue(name, keep_alive_s, preload=False)
        self._await(ticket, cancelled)
        return Lease(name)

    def release(self, lease: Lease) -> None:
        with self._cond:
            if lease.released:
                return
            lease.released = True
            self._leases -= 1
            if self._leases == 0:
                self._arm_locked()
                self._kick_locked()
            self._cond.notify_all()

    def preload(self, name: str, keep_alive_s: float | None = None, wait: bool = False,
                cancelled: Callable[[], bool] = _never) -> None:
        """Load `name` without a request behind it (Ollama's empty /api/chat). It then idles out like any model."""
        ticket = self._enqueue(name, keep_alive_s, preload=True)
        if wait:
            self._await(ticket, cancelled)

    def request_unload(self, name: str) -> bool:
        """Unload `name` as soon as no request holds it. False when it is not the loaded model."""
        with self._cond:
            if self._worker is None:
                self._sync_locked()
            if self._active != name:
                return False
            self._unload_requested = True
            self._kick_locked()
            self._cond.notify_all()
            return True

    # ---- state for the API and the page

    def model_status(self, name: str) -> dict:
        """llama.cpp's status for one model: loaded, loading, or unloaded (failed: true after a failed load)."""
        with self._cond:
            if self._worker is None:
                self._sync_locked()
            if name == self._active and not self._dirty:
                return {"value": "loaded"} if self._ready else {"value": "loading"}
            if name in self._last_error:
                return {"value": "unloaded", "failed": True}
            return {"value": "unloaded"}

    def loaded_name(self) -> str | None:
        """The configured model that serves right now, or None."""
        with self._cond:
            if self._worker is None:
                self._sync_locked()
            return self._active if self._ready else None

    def state(self) -> dict:
        with self._cond:
            if self._worker is None:
                self._sync_locked()
            expires = None
            if self._expires_at is not None and self._leases == 0 and self._active is not None:
                expires = int(self._wall() + max(0.0, self._expires_at - self._clock()))
            if self._unloading:
                phase = "unloading"
            elif self._dirty:
                phase = "failed"
            elif self._active is None:
                phase = "stopped"
            elif self._ready:
                phase = "ready"
            else:
                phase = "loading"
            return {
                "enabled": True,
                "idle_unload": self._idle_unload,
                "keep_alive_s": _seconds_or_none(self._keep_alive_default),
                "load_timeout_s": _seconds_or_none(self._load_timeout_s),
                "max_queue": self._max_queue,
                "active": self._active,
                "phase": phase,
                "leases": self._leases,
                "queued": len(self._queue),
                "expires_at": expires,
                "last_errors": dict(self._last_error),
            }

    def mark_unreachable(self, name: str) -> None:
        """Strata did not answer on its port for `name`: the next request starts it again, after an unload."""
        with self._cond:
            if self._active != name:
                return
            self._ready = False
            self._dirty = True
            self._expires_at = None
            self._cond.notify_all()

    # ---- background

    def start(self) -> None:
        """Start the monitor thread, which calls tick() every poll_s seconds."""
        with self._cond:
            if self._monitor is not None:
                return
            self._monitor = threading.Thread(target=self._monitor_loop, name="on-demand-monitor", daemon=True)
        self._monitor.start()

    def shutdown(self) -> None:
        """Container stop: nothing new starts, and requests waiting now get an error. Does not wait for the worker."""
        with self._cond:
            self._stopping = True
            for ticket in self._queue:
                ticket.error = ShuttingDown("The container is stopping.")
            self._queue.clear()
            self._cond.notify_all()
        self._monitor_stop.set()

    def tick(self) -> None:
        """Once a second: unload an idle model, and notice when a model the UI loaded has become ready."""
        with self._cond:
            if self._worker is not None or self._stopping:
                return
            self._sync_locked()
            if self._active is None:
                return
            if self._dirty:
                self._kick_locked()
                return
            poll = False
            if not self._ready and not self._unload_requested:
                if self._loader.launch_running():
                    self._ready_checks = READY_POLLS_AFTER_EXIT
                poll = self._ready_checks > 0
                self._ready_checks -= 1 if poll else 0
            name = self._active
            if not poll and not self._idle_expired_locked():
                return
        if poll:
            if self._loader.status(name).state == "ready":
                self._became_ready(name)
            return
        if not self._unload_requested and self._postponed_by_activity():
            return
        with self._cond:
            self._kick_locked()

    def _monitor_loop(self) -> None:
        while not self._monitor_stop.wait(self._poll_s):
            try:
                self.tick()
            except Exception as exc:  # the monitor keeps running; the message says why a tick failed
                supervisor_error(f"On-demand monitor: {exc}", key="on-demand-monitor")

    # ---- internals: requests

    def _enqueue(self, name: str, keep_alive_s: float | None, preload: bool) -> _Ticket:
        keep = self._keep_alive_default if keep_alive_s is None else keep_alive_s
        with self._cond:
            if self._stopping:
                raise ShuttingDown("The container is stopping.")
            if self._worker is None:
                self._sync_locked()
            if len(self._queue) >= self._max_queue:
                raise Busy(f"server busy, please try again. maximum pending requests exceeded ({self._max_queue}).")
            ticket = _Ticket(name, keep, preload)
            if (self._worker is None and not self._queue and self._ready and not self._dirty
                    and self._active == name and not self._loader.busy):
                self._grant_locked(ticket)
                return ticket
            self._queue.append(ticket)
            self._ensure_worker_locked()
            self._cond.notify_all()
            return ticket

    def _await(self, ticket: _Ticket, cancelled: Callable[[], bool]) -> None:
        deadline = self._clock() + self._load_timeout_s
        with self._cond:
            while not (ticket.granted or ticket.error is not None):
                if cancelled():
                    self._remove_locked(ticket)
                    raise Cancelled("The client went away.")
                if self._clock() >= deadline:
                    self._remove_locked(ticket)
                    raise LoadTimeout(
                        f"{ticket.name} did not finish loading within {human(self._load_timeout_s)} (LOAD_TIMEOUT). "
                        "It keeps loading; the next request waits for it again.")
                self._cond.wait(WAIT_TICK_S)
            if ticket.error is not None:
                raise ticket.error

    def _remove_locked(self, ticket: _Ticket) -> None:
        if ticket in self._queue:
            self._queue.remove(ticket)

    def _grant_locked(self, ticket: _Ticket) -> None:
        ticket.granted = True
        self._session_s = ticket.keep_alive_s
        if ticket.preload:
            if self._leases == 0:
                self._arm_locked()
            return
        self._leases += 1
        self._expires_at = None
        self._unload_requested = False

    def _grant_prefix_locked(self, name: str) -> None:
        """Grant the requests for `name` at the head of the queue. Later ones keep their place behind other models."""
        while self._queue and self._queue[0].name == name:
            self._grant_locked(self._queue.pop(0))

    def _fail_prefix_locked(self, name: str, cls: type[OnDemandError], message: str) -> None:
        while self._queue and self._queue[0].name == name:
            self._queue.pop(0).error = cls(message)
        self._cond.notify_all()

    # ---- internals: timers and the launcher's view

    def _arm_locked(self) -> None:
        if self._active is None or self._session_s == FOREVER:
            self._expires_at = None
        elif self._unload_requested:
            self._expires_at = self._clock()
        elif not self._idle_unload:
            self._expires_at = None
        else:
            self._expires_at = self._clock() + self._session_s

    def _idle_expired_locked(self) -> bool:
        if self._active is None or self._leases > 0:
            return False
        if self._unload_requested:
            return True
        return self._ready and self._expires_at is not None and self._clock() >= self._expires_at

    def _kick_locked(self) -> None:
        retry_due = self._clock() >= self._retry_at
        if self._queue or (self._dirty and self._leases == 0 and retry_due) or self._idle_expired_locked():
            self._ensure_worker_locked()

    def _sync_locked(self) -> None:
        """Follow the launcher where the UI changed the loaded model: a manual load is adopted, an unload forgotten."""
        if self._loader.busy:
            return
        current = self._loader.active
        if current == self._active:
            return
        self._active = current
        self._ready = False
        self._dirty = False
        self._unload_requested = False
        self._expires_at = None
        self._ready_checks = READY_POLLS_AFTER_EXIT

    def _postponed_by_activity(self) -> bool:
        """True when Strata's own port is in use (a client that is not on this supervisor): then the model stays."""
        try:
            info = self._fetch_activity()
        except Exception:
            info = None
        if not isinstance(info, dict):
            return False
        activity = info.get("activity") if isinstance(info.get("activity"), dict) else {}
        now = self._clock()
        session = self._session_s
        in_flight = activity.get("in_flight")
        last = activity.get("last_request_at")
        if isinstance(in_flight, (int, float)) and in_flight > 0:
            until = now + session
        elif isinstance(last, (int, float)) and last + session > self._wall():
            until = now + (last + session - self._wall())
        else:
            return False
        with self._cond:
            if self._leases == 0 and self._active is not None and not self._unload_requested:
                self._expires_at = until
        return True

    # ---- internals: the worker

    def _ensure_worker_locked(self) -> None:
        if self._worker is None:
            self._worker = threading.Thread(target=self._work, name="on-demand-worker", daemon=True)
            self._worker.start()

    def _work(self) -> None:
        try:
            self._run()
        except Exception as exc:  # never leave requests waiting on a worker that has died
            with self._cond:
                message = supervisor_error(f"Loading stopped unexpectedly: {exc}")
                for ticket in self._queue:
                    ticket.error = LoadFailed(message)
                self._queue.clear()
                self._dirty = self._active is not None
                self._worker = None
                self._cond.notify_all()

    def _run(self) -> None:
        while True:
            with self._cond:
                action, name, reason, nxt = self._decide_locked()
                if action == "stop":
                    self._worker = None
                    self._cond.notify_all()
                    return
                if action == "continue":
                    continue
                if action == "wait":
                    self._cond.wait(DRAIN_WAIT_S)
                    continue
            if action == "unload":
                self._unload(name, reason, nxt)
            elif action == "start":
                self._start(name)
            else:
                self._wait_ready(name)

    def _decide_locked(self) -> tuple[str, str | None, str, str | None]:
        """What the worker does next: (action, model, reason, the model that waits for the unload)."""
        if self._stopping:
            return "stop", None, "", None
        if self._active is None:
            self._dirty = False
        head = self._queue[0] if self._queue else None
        if head is not None and self._ready and not self._dirty and self._active == head.name:
            self._grant_prefix_locked(head.name)
            return "continue", None, "", None
        swap = head is not None and self._active is not None and self._active != head.name
        if head is None and not (self._dirty or self._idle_expired_locked()):
            return "stop", None, "", None
        if swap or self._dirty or self._idle_expired_locked():
            if self._leases > 0:
                return "wait", None, "", None
            if self._clock() < self._retry_at:
                if head is not None:
                    self._fail_prefix_locked(head.name, LoadFailed, self._unload_error or "The model did not unload.")
                    return "continue", None, "", None
                return "stop", None, "", None
            if swap:
                reason = "replace"
            elif self._dirty:
                reason = "failed"
            elif self._unload_requested:
                reason = "requested"
            else:
                reason = "idle"
            return "unload", self._active, reason, head.name if head is not None else None
        if self._active is None:
            return "start", head.name, "", None
        return "ready_wait", head.name, "", None

    def _unload(self, name: str | None, reason: str, nxt: str | None) -> None:
        with self._cond:
            self._unloading = True
        if reason == "replace":
            self._say(f"Unloading {name} to load {nxt}.")
        elif reason == "failed":
            self._say(f"Unloading {name} after its failed load.")
        elif reason == "requested":
            self._say(f"Unloading {name} on request.")
        else:
            self._say(f"Unloading {name}: unused for {human(self._session_s)} (KEEP_ALIVE).")
        error: str | None = None
        try:
            status = self._loader.unload()
            if not status.unloaded:
                error = f"{name} did not unload: it is {status.state}."
        except LaunchError as exc:
            if self._loader.busy:  # a unload from the web UI is in progress: its result settles it
                with self._cond:
                    self._unloading = False
                time.sleep(self._poll_s)
                return
            error = None if self._loader.active is None else supervisor_error(str(exc))
        with self._cond:
            self._unloading = False
            if error is None:
                self._active = None
                self._ready = False
                self._dirty = False
                self._unload_requested = False
                self._expires_at = None
                self._unload_error = None
                self._retry_at = float("-inf")
            else:
                self._unload_error = supervisor_error(error)
                self._retry_at = self._clock() + UNLOAD_RETRY_S
                self._unload_requested = False
                if reason == "idle":
                    self._expires_at = self._clock() + UNLOAD_RETRY_S
            self._cond.notify_all()
        if error is None:
            self._say(f"{name} is unloaded.")

    def _start(self, name: str) -> None:
        try:
            flags = self._flags_for(name)
            self._loader.start(name, flags)
        except Exception as exc:  # the launcher's or the config's own message goes to the waiting requests
            with self._cond:
                self._fail_prefix_locked(name, LoadFailed, supervisor_error(str(exc)))
            return
        with self._cond:
            self._active = name
            self._ready = False
            self._dirty = False
            self._unload_requested = False
            self._expires_at = None
            waiting = sum(1 for ticket in self._queue if ticket.name == name)
        self._say(f"Loading {name} for an API request ({waiting} waiting).")
        self._wait_ready(name)

    def _wait_ready(self, name: str) -> None:
        started = self._clock()
        while True:
            with self._cond:
                if self._stopping or self._active != name:
                    return
            running = self._loader.launch_running()
            status = self._loader.status(name)
            if status.state == "ready":
                self._became_ready(name, started)
                return
            error = self._loader.launch_error(name)
            if error is None and status.state == "failed":
                error = status.error or "Strata reports that the model failed."
            if error is None and not running and status.state == "stopped":
                error = "Strata did not start the model."
            if error is not None:
                self._load_failed(name, error)
                return
            if self._clock() - started >= self._load_timeout_s:
                with self._cond:
                    self._fail_prefix_locked(
                        name, LoadTimeout,
                        f"{name} did not finish loading within {human(self._load_timeout_s)} (LOAD_TIMEOUT). "
                        "It keeps loading; the next request waits for it again.")
                return
            time.sleep(self._poll_s)

    def _became_ready(self, name: str, started: float | None = None) -> None:
        with self._cond:
            if self._active != name or self._ready:
                return
            self._ready = True
            self._last_error.pop(name, None)
            self._grant_prefix_locked(name)
            if self._leases == 0:
                self._arm_locked()
            self._cond.notify_all()
        if started is None:
            self._say(f"{name} is ready.")
        else:
            self._say(f"{name} is ready (took {int(self._clock() - started)} s).")

    def _load_failed(self, name: str, error: str) -> None:
        message = strata_error(error, key=f"on-demand-load-{name}")
        with self._cond:
            self._last_error[name] = message
            self._ready = False
            self._dirty = True
            self._expires_at = None
            self._unload_requested = False
            self._fail_prefix_locked(name, LoadFailed, message)
            self._cond.notify_all()
