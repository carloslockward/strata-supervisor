"""Plain words under a line of `strata launch` that is wrong or says little (IMPLEMENTATION.md, section 7, "Plain words
under Strata's launch output"). Strata's line stays as it is; ours goes below it, tagged as the supervisor's own. Matched
by Strata's wording, so ours never shows once Strata stops writing that line."""

from __future__ import annotations

from pathlib import Path

from .model_config import DSV41, HY4

PICTURES_OFF = "Pictures could not be switched on"
DSV41_PICTURES = ("Pictures do work with this model: its picture reader file is installed. "
                  "Strata's message above is wrong for DeepSeek-V4.1-Flash-1214.")
# Strata 0.2.43 (settings.py): two warnings from Hy4.0, wrong for Hy4.1-Flash. hy4_flash.py config() gives the engine
# --parallel, and hy4_gguf.CONTEXTS goes up to 1M.
HY41_LINES = (
    ("Hy4-Flash answers one request at a time, so --parallel", "Hy4.1-Flash does take several requests at once: Strata passes "
     "the number on to the engine. Strata's message above is from the older Hy4.0."),
    ("is more than Hy4-Flash is set up for (128K)", "Strata offers Hy4.1-Flash up to 1M. Its message above is from the older Hy4.0."),
)


def explain(line: str, family: str, models_dir: Path | None) -> str | None:
    """The supervisor's words for one output line, or None.

    DeepSeek-V4.1-Flash-1214 (seen in Strata 0.2.40 to 0.2.42): runner.py check_pictures() asks describe_config() for
    `images`, which never says anything for this family, so the message comes at every load with pictures on. It would
    come without the picture reader's file too, and then it is right: so only when the file is there."""
    if (family == DSV41 and PICTURES_OFF in line and models_dir
            and any((models_dir / DSV41).glob("mmproj-*.gguf"))):
        return DSV41_PICTURES
    if family == HY4:   # Hy4.1-Flash only, api.load() leaves Hy4.0's builds out
        return next((text for start, text in HY41_LINES if start in line), None)
    return None
