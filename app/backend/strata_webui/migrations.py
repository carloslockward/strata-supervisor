"""What an update of the supervisor changes in /config, all in one place (user, 2027-01-02). Runs first of all at the
container start, before the start checks, so everything else knows only the new state.

Here belong only one-time steps from an older version to a newer one; cleaning up that is needed for good (a cut-off
model update, stale run settings) stays where it is. To add a file that moves: one entry in MOVES. To take one out again
(at the earliest with a 2.x version: somebody may come from any older one): delete its entry and its test.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .core.messages import supervisor_error, supervisor_info
from .core.ownership import Owner, make_dirs


@dataclass(frozen=True)
class Move:
    until: str               # the last version with the old place
    old: str                 # both below /config
    new: str
    drop_old: bool = False   # with both there (a step back to an older version) the new one counts; the old one goes, or stays


MOVES = (
    # the Model configs page shows the groups too, not only the dashboard
    Move("1.2.2", "supervisor-settings/dashboard-model-groups.toml", "supervisor-settings/model-config-groups.toml"),
    # the version whose news were shown; after a step back the older version shows its news once more (user: fine)
    Move("1.2.2", "last-seen-version", "supervisor-settings/last-seen-version", drop_old=True),
    # also until 1.2.2, but in the browsers and so not here: what was folded there (takeOver() in js/page-views.js)
)


def run(config_dir: Path, owner: Owner) -> None:
    """Every step on its own: one that fails is reported and keeps neither the others nor the start from going on."""
    for move in MOVES:
        try:
            _move(Path(config_dir), move, owner)
        except OSError as exc:
            supervisor_error(f"/config/{move.old} could not be moved to /config/{move.new} ({exc}).")


def _move(config_dir: Path, move: Move, owner: Owner) -> None:
    old, new = config_dir / move.old, config_dir / move.new
    if not old.is_file():
        return
    if not new.exists():
        make_dirs(new.parent, owner, stop_at=config_dir)
        os.rename(old, new)   # keeps its content, owner and rights
        supervisor_info(f"/config/{move.old} is now /config/{move.new}.")
    elif move.drop_old:
        old.unlink()
    else:
        supervisor_info(f"/config/{move.old} is not used any more: /config/{move.new} is there too and counts.")
