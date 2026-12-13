"""How busy the server's CPU is: every core of the host, not only this container (user, 2026-12-13).

/proc/stat is not namespaced by Docker, so inside the container it shows the host's CPU times. Its first line
("cpu ...") sums all cores in USER_HZ ticks: user nice system idle iowait irq softirq steal guest guest_nice. The
load is the share of non-idle ticks (idle and iowait count as idle; guest and guest_nice are already in user/nice)
between two samples. 100 % means every core was busy. The container's own cgroup time was used before; it stayed
near 0 % while the model ran on the graphics card, although the server was busy.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Callable

MIN_SAMPLE_S = 0.5  # two status reads closer than this (several open tabs) keep the last figure


def host_ticks(proc_stat: Path) -> tuple[int, int, int] | None:
    """`(busy, total, cores)` from /proc/stat since boot; None when it cannot be read."""
    try:
        lines = proc_stat.read_text(encoding="ascii").splitlines()
    except OSError:
        return None
    cores = sum(1 for line in lines if line.startswith("cpu") and line[3:4].isdigit())
    for line in lines:
        parts = line.split()
        if parts and parts[0] == "cpu":
            try:
                values = [int(v) for v in parts[1:9]]   # user .. steal; guest fields are part of user/nice
            except ValueError:
                return None
            if len(values) < 4:
                return None
            total = sum(values)
            idle = values[3] + (values[4] if len(values) > 4 else 0)
            return total - idle, total, max(cores, 1)
    return None


class CpuLoad:
    """The host's CPU load between the last two reads. The first read has no figure yet."""

    def __init__(self, proc_stat: Path = Path("/proc/stat"), clock: Callable[[], float] = time.monotonic) -> None:
        self._proc_stat = proc_stat
        self._clock = clock
        self._lock = threading.Lock()
        self._last: tuple[float, int, int] | None = None
        self._pct: float | None = None
        self._cores: int | None = None

    def read(self) -> dict:
        """`{"pct": 0-100 or None, "cpus": cores of the host or None}`."""
        ticks = host_ticks(self._proc_stat)
        now = self._clock()
        with self._lock:
            if ticks is None:
                self._last, self._pct, self._cores = None, None, None
            else:
                busy, total, self._cores = ticks
                if self._last is None or total < self._last[2] or busy < self._last[1]:
                    self._last = (now, busy, total)       # first sample, or the counters started over
                elif now - self._last[0] >= MIN_SAMPLE_S:
                    if total > self._last[2]:
                        self._pct = min(100.0, max(0.0, 100.0 * (busy - self._last[1]) / (total - self._last[2])))
                    self._last = (now, busy, total)
            return {"pct": None if self._pct is None else round(self._pct, 1), "cpus": self._cores}
