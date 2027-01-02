"""Plain words under a line of `strata launch` that is wrong or says little (IMPLEMENTATION.md, section 7, "Plain words
under Strata's launch output"). Strata's line stays as it is; ours goes below it, tagged as the supervisor's own. Matched
by Strata's wording, so ours never shows once Strata stops writing that line."""

from __future__ import annotations

import re

from .model_config import GLIMMER, HY4

# Warnings of `strata launch` that are wrong for Hy4.1-Flash. Strata 0.2.43 (settings.py): two from Hy4.0. hy4_flash.py config() gives the engine
# --parallel, and hy4_gguf.CONTEXTS goes up to 1M.
HY41_LINES = (
    ("Hy4-Flash answers one request at a time, so --parallel", "Hy4.1-Flash does take several requests at once: Strata passes "
     "the number on to the engine. Strata's message above is from the older Hy4.0."),
    # 0.2.45 (settings.py, check of the Qwen4 options): the new --effort for this model is missing in its exceptions
    ("--effort is for Qwen4-35B-A3B only", "Hy4.1-Flash does take the thinking effort: Strata passes it on. Its message above is wrong."),
    ("is more than Hy4-Flash is set up for (128K)", "Strata offers Hy4.1-Flash up to 1M. Its message above is from the older Hy4.0."),
)

# Strata 0.2.49 (params.py check_name(), seen): strata-glimmer takes --gpus, but the list in its --help leaves it out. model_config.to_flags() sets it.
GLIMMER_LINES = (
    ("This engine does not list --gpus", "You did not type --gpus: the web UI sets it, so that the engine uses the cards you chose. The engine takes it, "
     "Strata's message above is wrong."),
)

# Since Strata 0.2.47 (settings.py unknown_set_flag_note()): a --set name the engine's --help does not list is left out, and the
# model starts without it.
DROPPED = re.compile(r"This engine does not list --\S+, so --set (\S+) was dropped")


def dropped_line(line: str) -> str | None:
    """Strata's sentence about a setting it left out, without the mark in front of it; None for every other line."""
    found = DROPPED.search(line)
    return line[found.start():].strip() if found else None


def dropped_note(line: str, extra_set: list[str], version: str) -> str:
    """The supervisor's words for a dropped_line(): did the person type the setting under Advanced, or did the form set it?"""
    found = DROPPED.search(line)
    name = found.group(1) if found else ""
    if name in {e.partition("=")[0].replace("_", "-") for e in extra_set}:
        return (f'Strata did not accept the setting "{name}" and started the model without it. You entered it in this config\'s Settings, '
                'section "Advanced", field "Engine settings". Check the spelling there. If it is right, this version of Strata does '
                "not support it for this model.")
    return f'This comes from Strata {version} and not from your settings. Strata ignores the setting "{name}" and started the model without it.'


def explain(line: str, family: str) -> str | None:
    """The supervisor's words for one output line, or None."""
    if family == HY4:   # Hy4.1-Flash only, api.load() leaves Hy4.0's builds out
        return next((text for start, text in HY41_LINES if start in line), None)
    if family == GLIMMER:
        return next((text for start, text in GLIMMER_LINES if start in line), None)
    return None
