"""Plain words under a line of `strata launch` that is wrong or says little (IMPLEMENTATION.md, section 7, "Plain words
under Strata's launch output"). Strata's line stays as it is; ours goes below it, tagged as the supervisor's own. Matched
by Strata's wording, so ours never shows once Strata stops writing that line."""

from __future__ import annotations

from .model_config import HY4

# Warnings of `strata launch` that are wrong for Hy4.1-Flash. Strata 0.2.43 (settings.py): two from Hy4.0. hy4_flash.py config() gives the engine
# --parallel, and hy4_gguf.CONTEXTS goes up to 1M.
HY41_LINES = (
    ("Hy4-Flash answers one request at a time, so --parallel", "Hy4.1-Flash does take several requests at once: Strata passes "
     "the number on to the engine. Strata's message above is from the older Hy4.0."),
    # 0.2.45 (settings.py, check of the Qwen4 options): the new --effort for this model is missing in its exceptions
    ("--effort is for Qwen4-35B-A3B only", "Hy4.1-Flash does take the thinking effort: Strata passes it on. Its message above is wrong."),
    ("is more than Hy4-Flash is set up for (128K)", "Strata offers Hy4.1-Flash up to 1M. Its message above is from the older Hy4.0."),
)


def explain(line: str, family: str) -> str | None:
    """The supervisor's words for one output line, or None."""
    if family == HY4:   # Hy4.1-Flash only, api.load() leaves Hy4.0's builds out
        return next((text for start, text in HY41_LINES if start in line), None)
    return None
