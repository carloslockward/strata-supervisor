"""What the Hardware page shows about the machine (user, 2026-12-15, after llama-swap's overview): the system, the CPU and
details of each graphics card (architecture, driver, power limit). Everything is read from files the container sees
(/proc, /sys, /etc) and one extra `nvidia-smi` query; nothing here changes while the container runs, apart from a
power limit someone sets on the host, so the API keeps it a minute.

On Unraid the container sees the host's kernel (its release ends in "-Unraid"), the host's /sys (board name, cards)
and /proc/cpuinfo, but its own /etc/os-release (the image's Ubuntu), so the page names both: "Host kernel" and
"Container OS".
"""

from __future__ import annotations

import os
import platform
import re
import shutil
from pathlib import Path

from .gpus import NVIDIA_SMI_TIMEOUT_S, Runner, _read_properties, _read_text

# NVIDIA's compute capability (nvidia-smi compute_cap) to the architecture's name; first match wins.
NVIDIA_ARCH = [("12.", "Blackwell"), ("11.", "Blackwell"), ("10.", "Blackwell"), ("9.0", "Hopper"), ("8.9", "Ada Lovelace"),
               ("8.", "Ampere"), ("7.5", "Turing"), ("7.", "Volta"), ("6.", "Pascal"), ("5.", "Maxwell")]
# AMD's gfx target to the architecture's name; first match wins.
AMD_ARCH = [("gfx12", "RDNA 4"), ("gfx115", "RDNA 3.5"), ("gfx11", "RDNA 3"), ("gfx103", "RDNA 2"), ("gfx101", "RDNA"),
            ("gfx950", "CDNA 4"), ("gfx94", "CDNA 3"), ("gfx90a", "CDNA 2"), ("gfx908", "CDNA"), ("gfx90", "GCN 5 (Vega)")]


def system(sysfs: Path = Path("/sys"), etc: Path = Path("/etc"), meminfo: dict | None = None) -> dict:
    os_release = _os_release(etc / "os-release")
    board = " ".join(x for x in (_read_text(sysfs / "class/dmi/id/board_vendor"), _read_text(sysfs / "class/dmi/id/board_name")) if x)
    if not board:
        board = " ".join(x for x in (_read_text(sysfs / "class/dmi/id/sys_vendor"), _read_text(sysfs / "class/dmi/id/product_name")) if x)
    return {
        "host_kernel": platform.release() or None,
        "container_os": os_release.get("PRETTY_NAME") or None,
        "board": _clean_board(board) or None,
        "architecture": platform.machine() or None,
        "environment": "Container (Docker)" if Path("/.dockerenv").exists() else ("Container" if os.environ.get("container") else None),
        "memory_bytes": (meminfo or {}).get("total") or None,
    }


def cpu(cpuinfo: Path = Path("/proc/cpuinfo")) -> dict:
    """Model, vendor, sockets, physical cores and logical threads from /proc/cpuinfo (the host's CPUs)."""
    blocks = [b for b in (_read_text(cpuinfo) or "").split("\n\n") if b.strip()]
    procs = [dict((k.strip(), v.strip()) for k, _, v in (line.partition(":") for line in b.splitlines())) for b in blocks]
    procs = [p for p in procs if "processor" in p]
    if not procs:
        return {"model": None, "vendor": None, "sockets": None, "cores": None, "threads": None}
    sockets = {p.get("physical id", "0") for p in procs}
    cores = {(p.get("physical id", "0"), p.get("core id", p["processor"])) for p in procs}
    first = procs[0]
    return {
        "model": re.sub(r"\s+", " ", first.get("model name", "")) or None,
        "vendor": first.get("vendor_id") or None,
        "sockets": len(sockets),
        "cores": len(cores),
        "threads": len(procs),
    }


def nvidia_details(runner: Runner, binary: str | None = None) -> dict[int, dict]:
    """index -> {architecture, driver, power_limit_w}. One query; a driver that does not know a field (older drivers
    lack compute_cap) leaves it out. A failed query gives no details, the page then shows the basic tile only."""
    binary = binary or shutil.which("nvidia-smi")
    if not binary:
        return {}
    code, stdout = runner([binary, "--query-gpu=index,driver_version,power.limit,compute_cap", "--format=csv,noheader,nounits"],
                          NVIDIA_SMI_TIMEOUT_S)
    if code != 0:
        code, stdout = runner([binary, "--query-gpu=index,driver_version,power.limit", "--format=csv,noheader,nounits"],
                              NVIDIA_SMI_TIMEOUT_S)
        if code != 0:
            return {}
    return parse_nvidia_details(stdout)


def parse_nvidia_details(stdout: str) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for line in stdout.splitlines():
        fields = [f.strip() for f in line.split(",")]
        if len(fields) < 3 or not fields[0].isdigit():
            continue
        cap = fields[3] if len(fields) > 3 else ""
        out[int(fields[0])] = {
            "vendor": "NVIDIA",
            "architecture": _arch(cap, NVIDIA_ARCH, cap and f"compute {cap}"),
            "driver": f"NVIDIA {fields[1]}" if _known(fields[1]) else None,
            "power_limit_w": round(float(fields[2])) if _number(fields[2]) else None,
        }
    return out


def amd_details(sysfs: Path = Path("/sys")) -> dict[int, dict]:
    """index -> {architecture, driver, power_limit_w}, numbered like AmdKfd (KFD nodes, CPU nodes skipped). The driver
    is the kernel's amdgpu; its power cap comes from the card's hwmon (power1_cap, microwatts)."""
    nodes_dir = sysfs / "class/kfd/kfd/topology/nodes"
    if not nodes_dir.is_dir():
        return {}
    out: dict[int, dict] = {}
    kernel = platform.release()
    for node in sorted((p for p in nodes_dir.iterdir() if p.name.isdigit()), key=lambda p: int(p.name)):
        props = _read_properties(node / "properties")
        try:
            version = int(props.get("gfx_target_version") or 0)
            simds = int(props.get("simd_count") or 0)
        except ValueError:
            continue
        if version == 0 or simds == 0:
            continue
        gfx = f"gfx{version // 10000}{(version // 100) % 100:x}{version % 100:x}"
        device = sysfs / f"class/drm/renderD{props.get('drm_render_minor', '')}/device"
        cap = None
        for hwmon in sorted((device / "hwmon").glob("hwmon*")) if (device / "hwmon").is_dir() else []:
            raw = _read_text(hwmon / "power1_cap")
            if raw and raw.isdigit():
                cap = round(int(raw) / 1e6)
                break
        version_file = _read_text(sysfs / "module/amdgpu/version")
        out[len(out)] = {
            "vendor": "AMD",
            "architecture": _arch(gfx, AMD_ARCH, gfx, suffix=f" ({gfx})"),
            "driver": f"amdgpu {version_file}" if version_file else f"amdgpu (kernel {kernel})" if kernel else "amdgpu",
            "power_limit_w": cap,
        }
    return out


def _arch(key: str, table: list[tuple[str, str]], fallback: str | None, suffix: str = "") -> str | None:
    if not key or key.startswith("["):   # nvidia-smi's [N/A], [Not Supported]
        return None
    name = next((n for prefix, n in table if key.startswith(prefix)), None)
    return f"{name}{suffix}" if name else fallback


def _known(raw: str) -> bool:
    return bool(raw) and not raw.startswith("[")


def _number(raw: str) -> bool:
    try:
        float(raw)
    except ValueError:
        return False
    return True


def _os_release(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in (_read_text(path) or "").splitlines():
        key, sep, value = line.partition("=")
        if sep:
            out[key.strip()] = value.strip().strip('"')
    return out


def _clean_board(text: str) -> str:
    # Firmware placeholders some boards ship instead of a name
    return "" if re.fullmatch(r"(?i)\s*(to be filled by o\.e\.m\.|default string|system product name|\s)*", text or "") else text.strip()
