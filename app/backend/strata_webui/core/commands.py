"""Running commands and reading their JSON output, plus a small cache shared by request threads."""

from __future__ import annotations

import json
import subprocess
import threading
import time
from typing import Callable

Runner = Callable[[list[str], float], tuple[int, str]]


def run_command(args: list[str], timeout_s: float) -> tuple[int, str]:
    """Run an argument list (never a shell) and return (exit code, stdout); -1 if it could not run or timed out."""
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=timeout_s, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return -1, str(exc)
    return done.returncode, done.stdout


def first_json(stdout: str) -> object | None:
    """The first JSON value in a command's output; some strata commands print a text line after it."""
    text = stdout.lstrip()
    if not text:
        return None
    try:
        value, _ = json.JSONDecoder().raw_decode(text)
    except ValueError:
        return None
    return value


def last_json_line(stdout: str) -> object | None:
    """The last line that parses as JSON. Strata code may print other text before it."""
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                continue
    return None


ERROR_TTL_S = 10.0


class Cached:
    """A value computed at most once per `ttl_s` seconds, shared by all request threads.

    A result that is a dict with a non-empty "error" is kept only ERROR_TTL_S seconds, so a failure
    (for example a catalog probe during start) is retried soon instead of sticking for minutes.

    While a fresh value is computed (get(fresh=True)), other threads still get the last valid one at once and do not
    wait for it (user, 2026-12-16: the Models page asks for Strata's list fresh and for the files at the same time, and
    the files waited the whole probe). A thread waits only when there is no valid value: never computed, expired or
    invalidated. Computing runs one at a time; a fresh request that waited for another computation takes its result
    only when that one began after it was asked (so a change just before the request is in it).
    """

    def __init__(self, compute: Callable[[], object], ttl_s: float) -> None:
        self._compute = compute
        self._ttl = ttl_s
        self._lock = threading.Lock()          # guards the fields below, held only briefly
        self._computing = threading.Lock()     # one computation at a time
        self._value: object = None
        self._at = float("-inf")
        self._valid_for = ttl_s
        self._generation = 0                   # raised by invalidate(): a result computed before it is not kept as valid
        self._started = float("-inf")          # when the computation of the kept value began

    def invalidate(self) -> None:
        """The next get() computes the value again; nothing runs now."""
        with self._lock:
            self._at = float("-inf")
            self._generation += 1

    def _valid(self) -> bool:
        return self._at != float("-inf") and time.monotonic() - self._at <= self._valid_for

    def get(self, fresh: bool = False) -> object:
        asked = time.monotonic()
        with self._lock:
            if not fresh and self._valid():
                return self._value
        with self._computing:
            with self._lock:
                # computed by another thread while this one waited, after it asked (fresh) or at all (not fresh)
                if self._valid() and (not fresh or self._started >= asked):
                    return self._value
                generation = self._generation
            started = time.monotonic()
            value = self._compute()
            failed = isinstance(value, dict) and bool(value.get("error"))
            with self._lock:
                self._value = value
                if generation == self._generation:
                    self._at = time.monotonic()
                    self._started = started
                    self._valid_for = min(self._ttl, ERROR_TTL_S) if failed else self._ttl
            return value
