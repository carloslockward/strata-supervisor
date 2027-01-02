"""The download queue: model files fetched without starting the model, and newer files of installed models.

One entry runs at a time (user, 2026-12-30): Strata loads a big file over up to 16 connections already, models share
files (picture reader, drafter, Engram table), and its setup has no lock against a second run (setup.py, Strata 0.2.46).
A loaded model goes on answering meanwhile. The rules:

- The first entry that may run now starts. One that has to wait for an unload keeps its place and holds up nothing.
- Nothing starts while a model is loading or unloading. A waiting entry locks nothing; only the running one keeps a load
  back (Launcher.start()).
- The running entry can be paused by itself (hold(); user, 2026-12-30): it goes back to the top of the queue, is passed over
  until it is continued, and the next one starts.
- "Pause queue" is the same for every entry, the running one first, so the order stays; "Continue queue" lets all of them go
  on. There is no pause besides that of the entries, so each shows whether it is paused and can go on alone.
- An entry the disk has no room for does not start: it is paused, says so, and holds up nothing. The person lets it go on
  (user, 2026-12-30: not by itself once there is room); then the room is looked at again.
- What the person set for all downloads (Settings page: only in a time window, not beside a loaded model; user, 2027-01-02)
  keeps every entry waiting, and ends the running one the way a pause does; but it is not paused, so it goes on by itself.
- Cancelling the running entry pauses the waiting ones, so nothing starts at once and a load can go in between.
- Kept in memory only: after a container restart the queue is empty. Finished pieces stay on the disk, so the same
  download goes on where it was.

What an entry does, and whether it may run beside the loaded model, comes from AppState (api.py): this module only keeps
the order.
"""

from __future__ import annotations

import itertools
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from ..core import logbuf
from ..strata.launcher import LaunchError, Launcher
from ..strata.model_config import ConfigError

FINISHED_MAX = 20
TICK_S = 1.0


@dataclass
class Item:
    kind: str                    # "download" (a config's build) or "update" (a newer file of an installed build)
    key: str                     # the config's name, or the path of the old file: the same thing is queued once
    family: str
    model: str
    label: str                   # the config's name, or the entry of the Models page
    bytes: int | None = None     # still to download, as far as known when it was added
    id: int = 0
    state: str = "queued"        # queued, running, pausing, cancelling, done, failed, cancelled
    held: bool = False           # paused: keeps its place, is passed over until the person continues it
    short: bool = False          # paused because the disk had no room for it
    begun: bool = False          # some of it is on the disk: taking it off the list asks whether that stays
    discard: bool = False        # cancelled with "delete what is downloaded"
    freed: int | None = None     # bytes that gave back
    error: str | None = None     # tagged (core/messages.py)
    ended: float | None = None   # time.time()
    data: dict = field(default_factory=dict, repr=False)


class DownloadQueue:
    def __init__(self, launcher: Launcher, start: Callable[[Item], None], blocked: Callable[[Item], str | None],
                 finished: Callable[[Item, dict], None], failed: Callable[[str], str],
                 no_room: Callable[[Item], str | None] = lambda item: None,
                 discard: Callable[[Item], None] = lambda item: None,
                 held_back: Callable[[], str | None] = lambda: None) -> None:
        """`start` begins an entry through the launcher, `blocked` says why it has to wait or None, `finished` hears how
        a run ended (Launcher.install_state()), `failed` tags the reason of an entry that could not start, `no_room` says
        what the disk lacks for it, or None, `discard` deletes what an entry has downloaded so far, `held_back` says why nothing may download
        now, or None (`blocked` says it for the waiting ones)."""
        self._launcher, self._start, self._blocked = launcher, start, blocked
        self._finished_hook, self._failed, self._no_room = finished, failed, no_room
        self._discard, self._held_back = discard, held_back
        self._lock = threading.RLock()
        self._ids = itertools.count(1)
        self.running: Item | None = None
        self.waiting: list[Item] = []
        self.finished: list[Item] = []   # newest first

    # ---- changes from the page

    def add(self, item: Item) -> Item:
        with self._lock:
            current = [self.running] if self.running else []
            if any(i.kind == item.kind and i.key == item.key for i in current + self.waiting):
                raise LaunchError(f"{item.label} is in the download queue already.")
            self.finished = [i for i in self.finished if (i.kind, i.key) != (item.kind, item.key)]
            item.id = next(self._ids)
            self._look_for_room(item)   # said at once, not first when its turn comes
            self.waiting.append(item)
        self.tick()
        return item

    def move(self, item_id: int, before: int | None) -> None:
        """Put a waiting entry in front of another one, or at the end (None)."""
        with self._lock:
            item = self._waiting(item_id)
            if before == item_id:
                return
            target = self._waiting(before) if before is not None else None
            self.waiting.remove(item)
            self.waiting.insert(self.waiting.index(target) if target else len(self.waiting), item)

    def remove(self, item_id: int, discard: bool = False) -> None:
        """Take a waiting or finished entry off the list. Its files stay, unless `discard` for a waiting one."""
        with self._lock:
            if any(i.id == item_id for i in self.finished):
                self.finished = [i for i in self.finished if i.id != item_id]
                return
            item = self._waiting(item_id)
            self.waiting.remove(item)
            if discard:
                self._discard(item)

    def cancel(self, item_id: int, discard: bool = False) -> None:
        """End the running entry. `discard`: delete what it has downloaded, once its setup has ended; not when it was
        done before the signal came."""
        with self._lock:
            if self.running is None or self.running.id != item_id:
                raise LaunchError("This download is not running (any more).")
            if self.running.state == "cancelling":
                return
            pausing = self.running.state == "pausing"   # its setup is being ended already
            self.running.state, self.running.discard = "cancelling", discard
            self._hold_waiting(True)
        if not pausing:
            threading.Thread(target=self._launcher.cancel_install, daemon=True).start()

    def hold(self, item_id: int, held: bool) -> None:
        """Pause one entry, or let it go on. The running one is ended (its finished pieces stay) and the next starts."""
        with self._lock:
            if self.running is not None and self.running.id == item_id:
                self._hold_running(held)
            else:
                item = self._waiting(item_id)
                item.held, item.short = held, False
                if not held and (reason := self._look_for_room(item)):
                    raise LaunchError(f"{item.label}: {reason}. Free some space, then continue it.")
        self.tick()

    def _hold_waiting(self, held: bool) -> None:
        for item in self.waiting:
            if held:
                item.held = True      # one without room keeps saying so
            elif item.held:
                item.held = item.short = False
                self._look_for_room(item)

    def _look_for_room(self, item: Item) -> str | None:
        """Pause an entry the disk has no room for; the reason, or None when there is room."""
        reason = self._no_room(item)
        if reason:
            item.held = item.short = True
        return reason

    def _hold_running(self, held: bool) -> None:
        item = self.running
        if item.state == "running" and held:
            item.state, item.held = "pausing", True
            threading.Thread(target=self._launcher.cancel_install, daemon=True).start()
        elif item.state == "pausing":   # continued before its setup has ended: it starts again right after
            item.held = held

    def pause(self, paused: bool) -> None:
        """Pause every entry, or let every one go on. The running one goes to the top, so the order stays."""
        with self._lock:
            self._hold_waiting(paused)
            if self.running is not None:
                self._hold_running(paused)
        self.tick()

    def clear(self) -> None:
        with self._lock:
            self.finished = []

    def rename_config(self, name: str, new_name: str) -> None:
        with self._lock:
            for item in [*self.waiting, *self.finished, *([self.running] if self.running else [])]:
                if item.kind == "download" and item.key == name:
                    item.key = item.label = new_name

    def forget_config(self, name: str) -> None:
        """A deleted config: its waiting download goes too. A running one ends by itself or with Cancel."""
        with self._lock:
            keep = lambda i: i.kind != "download" or i.key != name  # noqa: E731
            self.waiting, self.finished = [i for i in self.waiting if keep(i)], [i for i in self.finished if keep(i)]

    def _waiting(self, item_id: int | None) -> Item:
        item = next((i for i in self.waiting if i.id == item_id), None)
        if item is None:
            raise LaunchError("This entry is not waiting in the queue (any more).")
        return item

    # ---- work

    def tick(self) -> None:
        """Settle a run that has ended and start the next entry that may run."""
        with self._lock:
            if self.running is not None:
                run = self._launcher.install_state()
                if run["running"]:
                    if self.running.state == "running" and (reason := self._held_back()):
                        logbuf.log("[i]", f"Download of {self.running.label} stopped for now, {reason}.")
                        self.running.state = "pausing"   # not held: back to the top, and on again once it may
                        threading.Thread(target=self._launcher.cancel_install, daemon=True).start()
                    return
                item, self.running = self.running, None
                if item.state == "pausing" and run["cancelled"] and run["exit_code"]:
                    item.state = "queued"
                    self.waiting.insert(0, item)
                else:   # exit code 0: it was done before the signal came
                    item.held = False
                    item.state = "done" if not run["exit_code"] else "cancelled" if run["cancelled"] else "failed"
                    self._end(item)
                self._finished_hook(item, run)
                if item.state == "cancelled" and item.discard:
                    self._discard(item)
            if self._launcher.busy or self._launcher.launch_running() or self._launcher.install_running():
                return
            for item in list(self.waiting):
                if item.held or self._blocked(item) or self._look_for_room(item):
                    continue
                try:
                    self._start(item)
                except LaunchError:   # a load began in this moment: it stays in its place
                    return
                except (ConfigError, OSError) as exc:
                    self.waiting.remove(item)
                    item.state, item.error = "failed", self._failed(f"{item.label}: {exc}")
                    self._end(item)
                    continue
                self.waiting.remove(item)
                item.state, item.begun = "running", True
                self.running = item
                break

    def _end(self, item: Item) -> None:
        item.ended = time.time()
        self.finished = [item, *self.finished][:FINISHED_MAX]

    def run_forever(self) -> None:
        """The supervisor's worker thread."""
        while True:
            time.sleep(TICK_S)
            try:
                self.tick()
            except Exception as exc:  # noqa: BLE001 - one odd answer must not end the queue for good
                logbuf.log("[!]", f"Download queue: {type(exc).__name__}: {exc}")

    # ---- read

    def snapshot(self) -> dict:
        with self._lock:
            def view(item: Item) -> dict:
                return {k: getattr(item, k) for k in ("id", "kind", "key", "family", "model", "label", "bytes", "state", "held", "begun", "freed", "error", "ended")}
            return {"paused": bool(self.waiting) and all(i.held for i in self.waiting), "running": view(self.running) if self.running else None,
                    "waiting": [{**view(i), "blocked": self._blocked(i),
                                 # as it is now: without a reason any more it is just paused, and can be continued
                                 "no_room": self._no_room(i) if i.short else None} for i in self.waiting],
                    "finished": [view(i) for i in self.finished]}
