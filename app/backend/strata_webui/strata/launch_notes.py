"""Plain words under a line of `strata launch` that is wrong or says little (IMPLEMENTATION.md, section 7, "Plain words
under Strata's launch output"). Strata's line stays as it is; ours goes below it, tagged as the supervisor's own. Matched
by Strata's wording, so ours never shows once Strata stops writing that line."""

from __future__ import annotations

from .model_config import HY4, QWEN4

# Warnings of `strata launch` that are wrong for Hy4.1-Flash. Strata 0.2.43 (settings.py): two from Hy4.0. hy4_flash.py config() gives the engine
# --parallel, and hy4_gguf.CONTEXTS goes up to 1M.
HY41_LINES = (
    ("Hy4-Flash answers one request at a time, so --parallel", "Hy4.1-Flash does take several requests at once: Strata passes "
     "the number on to the engine. Strata's message above is from the older Hy4.0."),
    # 0.2.45 (settings.py, check of the Qwen4 options): the new --effort for this model is missing in its exceptions
    ("--effort is for Qwen4-35B-A3B only", "Hy4.1-Flash does take the thinking effort: Strata passes it on. Its message above is wrong."),
    ("is more than Hy4-Flash is set up for (128K)", "Strata offers Hy4.1-Flash up to 1M. Its message above is from the older Hy4.0."),
)

# Strata bug, seen with 0.2.46 (engine 0.1.98, RX 7900 XTX; Strata issue #12437): with --kv-grow, Strata's own choice for the
# Qwen4 Compact, Balanced and Ultra builds, the AMD engine gets no memory for the experts, however much is free on the card.
HIP_GROW_LINE = "hipMemCreate failed: out of memory"
HIP_GROW_NOTE = ("This can be a fault in Strata's AMD engine and not a full card. What helps then: open this config's Settings, "
                 "section “Advanced”, set “Growing context cache” to “off”, save and load again.")


def explain(line: str, family: str, kv_grow: str = "") -> str | None:
    """The supervisor's words for one output line, or None. `kv_grow`: the config's choice; with "off" our advice is taken already."""
    if family == QWEN4 and kv_grow != "off" and HIP_GROW_LINE in line:
        return HIP_GROW_NOTE
    if family == HY4:   # Hy4.1-Flash only, api.load() leaves Hy4.0's builds out
        return next((text for start, text in HY41_LINES if start in line), None)
    return None
