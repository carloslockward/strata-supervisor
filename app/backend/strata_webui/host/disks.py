"""The server's disks and how busy they are (user, 2027-01-02: the disk is chosen on the Settings page).

Docker namespaces neither /sys/block nor /proc/diskstats, so the container sees every disk of the host and its counters
without extra rights. Which disk the models are on cannot be found in every case (on Unraid /mnt/user is shfs, a FUSE
file system with no device behind it), so the person picks it.

Only whole physical disks are offered: the entries of /sys/block with a `device` link. Loop, zram, device mapper,
software RAID (also Unraid's md devices) and ZFS volumes have none; their reads and writes show on the disks below.

A disk is remembered by its `wwid`, not by its name: sda can be sdb after the next boot. The kernel keeps the wwid and
the counters in memory, so reading them does not touch the disk.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Callable

from .gpus import _read_text

SECTOR = 512            # /proc/diskstats and /sys/block/*/size count 512-byte sectors, whatever the disk uses
MIN_SAMPLE_S = 0.5      # two status reads closer than this (several open tabs) keep the last figures
PEAK_MIN_BPS = 100_000_000   # the least full length of the speed bars, so a few MB/s do not fill them
MAX_SAMPLE_S = 30.0     # no page was open for a while: start over instead of showing the mean of that time


def list_disks(sysfs: Path = Path("/sys")) -> list[dict]:
    """Every whole disk: [{"id", "device", "model", "size_bytes", "kind"}], sorted by device name."""
    out: list[dict] = []
    try:
        entries = sorted((sysfs / "block").iterdir(), key=lambda p: (len(p.name), p.name))   # sdb before sdaa
    except OSError:
        return []
    for path in entries:
        # sr: optical drives; hidden: the single paths of a multipath NVMe disk
        if not (path / "device").exists() or path.name.startswith("sr") or _read_text(path / "hidden") == "1":
            continue
        size = _read_text(path / "size") or ""
        if not size.isdigit() or int(size) == 0:      # a card reader without a card
            continue
        out.append({
            "id": _read_text(path / "wwid") or _read_text(path / "device/wwid") or path.name,
            "device": path.name,
            "model": _model(path),
            "size_bytes": int(size) * SECTOR,
            "kind": _kind(path),
        })
    ids = [d["id"] for d in out]
    for disk in out:
        if ids.count(disk["id"]) > 1:                 # cheap USB cases all report the same one
            disk["id"] = disk["device"]
    return out


def _model(path: Path) -> str | None:
    model = " ".join((_read_text(path / "device/model") or "").split())
    vendor = " ".join((_read_text(path / "device/vendor") or "").split())
    # SATA disks have the vendor "ATA"; virtio and NVMe give a PCI number or nothing
    if vendor and vendor != "ATA" and not vendor.startswith("0x") and not model.lower().startswith(vendor.lower()):
        model = f"{vendor} {model}".strip()
    return model or None


def _kind(path: Path) -> str:
    if path.name.startswith("nvme"):
        return "NVMe SSD"
    kind = "HDD" if _read_text(path / "queue/rotational") == "1" else "SSD"
    return f"{kind} (USB)" if any(part.startswith("usb") for part in path.resolve().parts) else kind


def read_counters(diskstats: Path) -> dict[str, tuple[int, int, int]]:
    """device name -> (bytes read, bytes written, ms with at least one request in flight), since boot."""
    try:
        lines = diskstats.read_text(encoding="ascii").splitlines()
    except (OSError, UnicodeDecodeError):
        return {}
    out: dict[str, tuple[int, int, int]] = {}
    for line in lines:
        f = line.split()
        try:
            out[f[2]] = (int(f[5]) * SECTOR, int(f[9]) * SECTOR, int(f[12]))
        except (IndexError, ValueError):
            continue
    return out


class DiskLoad:
    """Speed and load of chosen disks between the last two reads. A disk's first read has no figures yet."""

    def __init__(self, sysfs: Path = Path("/sys"), diskstats: Path = Path("/proc/diskstats"),
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._sysfs = sysfs
        self._diskstats = diskstats
        self._clock = clock
        self._lock = threading.Lock()
        self._last: dict[str, tuple[float, tuple[int, int, int]]] = {}   # device -> (time, counters)
        self._figures: dict[str, dict] = {}
        self._peak: dict[str, int] = {}     # disk id -> highest speed seen since the start, read or write

    def list(self) -> list[dict]:
        return list_disks(self._sysfs)

    def read(self, ids: list[str]) -> list[dict]:
        """One entry per id, in that order: list_disks() plus `found`, `read_bps`, `write_bps` and `busy_pct` (None
        before the second read), and `peak_bps`, the full length of the speed bars: no disk says how fast it can be, so
        it is the highest speed seen since the start, at least PEAK_MIN_BPS. A disk that is not there any more has only `id` and `found`: false."""
        if not ids:
            with self._lock:
                self._last, self._figures = {}, {}
            return []
        disks = {d["id"]: d for d in self.list()}
        with self._lock:
            counters = read_counters(self._diskstats)
            now = self._clock()
            out = []
            for i in ids:
                if i not in disks:
                    out.append({"id": i, "found": False})
                    continue
                figures = self._sample(disks[i]["device"], counters, now)
                self._peak[i] = max(self._peak.get(i, PEAK_MIN_BPS), figures["read_bps"] or 0, figures["write_bps"] or 0)
                out.append({**disks[i], "found": True, **figures, "peak_bps": self._peak[i]})
            return out

    def _sample(self, device: str, counters: dict, now: float) -> dict:
        none = {"read_bps": None, "write_bps": None, "busy_pct": None}
        new = counters.get(device)
        if new is None:
            self._last.pop(device, None)
            self._figures.pop(device, None)
            return none
        before = self._last.get(device)
        if before is not None and now - before[0] < MIN_SAMPLE_S:
            return self._figures.get(device, none)
        self._last[device] = (now, new)
        # the first sample, one after a long pause, or the counters started over (disk unplugged and back)
        if before is None or now - before[0] > MAX_SAMPLE_S or any(n < o for n, o in zip(new, before[1])):
            self._figures.pop(device, None)
            return none
        seconds = now - before[0]
        read, written, busy_ms = (n - o for n, o in zip(new, before[1]))
        self._figures[device] = {"read_bps": round(read / seconds), "write_bps": round(written / seconds),
                                 "busy_pct": round(min(100.0, busy_ms / (10 * seconds)), 1)}
        return self._figures[device]
