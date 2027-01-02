"""Two Strata bugs in files Strata keeps for itself below its install folder, put right before Strata reads them
(IMPLEMENTATION.md, section 7, "Strata's own files, put right before a call")."""

from __future__ import annotations

import json
import os
from pathlib import Path

INSTALL_DIR = "/data/install"      # the image sets STRATA_INSTALL_DIR to it
PICTURES_OFF = "ui_vision_enabled"


def install_dir() -> Path:
    return Path(os.environ.get("STRATA_INSTALL_DIR") or INSTALL_DIR)


def forget_hardware(folder: Path | None = None) -> None:
    """Delete the hardware Strata kept on disk (0.2.49, tools/strata_mcp.py hardware()). With that file a new Strata process reads the
    cards again in the background while it asks for its models, and can then see only 6 of its families (Strata issue #13149); the
    cards and the free RAM in it can be a day old, too. Without the file Strata asks the cards at every call, as up to 0.2.48.
    Called right before every call of Strata that lists or starts models."""
    try:
        ((folder or install_dir()) / ".strata-mcp" / "hardware-cache.json").unlink(missing_ok=True)
    except OSError:
        pass   # no folder yet, or not ours to change: Strata's own behaviour


def let_inkling_read_pictures(model: str, folder: Path | None = None) -> bool:
    """Take "pictures are off" out of the run config of an Inkling-2-Mini build, before a load with pictures on. Strata's setup
    writes it when it runs without pictures (0.2.49), keeps it when it runs again with them (setup.py carry_over()), and its
    server then starts the model without the picture reader. True when the file was changed."""
    path = (folder or install_dir()) / f"strata-inkling-2-mini-{model.lower()}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get(PICTURES_OFF) is not False:
            return False
        del data[PICTURES_OFF]
        tmp = path.with_name(path.name + ".supervisor")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.replace(tmp, path)
        return True
    except (OSError, ValueError):   # not installed yet, or unreadable: Strata's setup writes it new
        return False
