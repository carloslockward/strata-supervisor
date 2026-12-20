"""Tests for the on-demand scheduler (strata/scheduler.py) with a fake launcher and a fake clock.

Run from the repo root: python3 -m unittest discover -s test/python
"""

from __future__ import annotations

import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "backend"))

from strata_webui.strata import scheduler as sch  # noqa: E402
from strata_webui.strata.launcher import LaunchError, RuntimeStatus  # noqa: E402


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


class FakeLoader:
    """Stands in for the launcher: `finish_load` and `fail_load` decide how a start ends."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self._active: str | None = None
        self.busy = False
        self.states: dict[str, str] = {}
        self.errors: dict[str, str] = {}
        self.running = False
        self.start_error: str | None = None

    @property
    def active(self) -> str | None:
        return self._active

    def start(self, name: str, model_flags: list[str]) -> None:
        self.calls.append(("start", name))
        if self.start_error:
            raise LaunchError(self.start_error)
        self._active = name
        self.states[name] = "starting"
        self.errors.pop(name, None)
        self.running = True

    def status(self, name: str) -> RuntimeStatus:
        state = self.states.get(name, "stopped") if name == self._active else "stopped"
        return RuntimeStatus(state, {})

    def launch_error(self, name: str) -> str | None:
        return None if self.running else self.errors.get(name)

    def launch_running(self) -> bool:
        return self.running

    def unload(self) -> RuntimeStatus:
        self.calls.append(("unload", self._active))
        if self._active is None:
            raise LaunchError("No model was started by this UI.")
        self.states[self._active] = "stopped"
        self._active = None
        self.running = False
        return RuntimeStatus("stopped", {})

    def finish_load(self, name: str) -> None:
        self.states[name] = "ready"
        self.running = False

    def fail_load(self, name: str, message: str) -> None:
        self.states[name] = "failed"
        self.errors[name] = message
        self.running = False


def wait_for(predicate, timeout: float = 5.0) -> None:
    end = time.time() + timeout
    while time.time() < end:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition not reached in time")


class Caller:
    """Runs acquire() in a thread and keeps what it got."""

    def __init__(self, od: sch.OnDemand, name: str, keep: float | None = None, cancelled=None) -> None:
        self.result = None
        self.error: Exception | None = None
        self.thread = threading.Thread(target=self._run, args=(od, name, keep, cancelled), daemon=True)
        self.thread.start()

    def _run(self, od, name, keep, cancelled) -> None:
        try:
            self.result = od.acquire(name, keep, cancelled or (lambda: False))
        except Exception as exc:
            self.error = exc


class DurationTest(unittest.TestCase):
    def test_go_style_and_seconds(self) -> None:
        self.assertEqual(sch.parse_duration("5m"), 300)
        self.assertEqual(sch.parse_duration("1h30m"), 5400)
        self.assertEqual(sch.parse_duration("90s"), 90)
        self.assertEqual(sch.parse_duration("90"), 90)
        self.assertEqual(sch.parse_duration(90), 90)
        self.assertEqual(sch.parse_duration("1.5s"), 1.5)
        self.assertEqual(sch.parse_duration("250ms"), 0.25)
        self.assertEqual(sch.parse_duration("0"), 0)

    def test_negative_is_forever(self) -> None:
        self.assertEqual(sch.parse_duration("-1"), sch.FOREVER)
        self.assertEqual(sch.parse_duration("-5m"), sch.FOREVER)

    def test_rejects_garbage(self) -> None:
        for bad in ("", "5x", "m", "1h-2m", "five minutes", None, True):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                sch.parse_duration(bad)


class SchedulerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.loader = FakeLoader()
        self.clock = Clock()
        self.od = self.make()
        self.addCleanup(self.od.shutdown)

    def make(self, **kw) -> sch.OnDemand:
        kw.setdefault("poll_s", 0.01)
        return sch.OnDemand(
            self.loader,
            flags_for=lambda name: ["--model", name],
            clock=self.clock,
            wall=lambda: self.clock.t + 1.7e9,
            say=lambda message: None,
            **kw,
        )

    def load(self, name: str, keep: float | None = None, od: sch.OnDemand | None = None):
        """Request `name`, let the launch finish, and return the lease."""
        od = od or self.od
        caller = Caller(od, name, keep)
        wait_for(lambda: ("start", name) in self.loader.calls or caller.error is not None)
        self.loader.finish_load(name)
        caller.thread.join(5)
        if caller.error is not None:
            raise caller.error
        return caller.result

    def unloads(self) -> list:
        return [c for c in self.loader.calls if c[0] == "unload"]

    def starts(self) -> list:
        return [c for c in self.loader.calls if c[0] == "start"]

    def test_first_request_loads_and_then_idles_out(self) -> None:
        lease = self.load("a")
        self.assertEqual(self.od.state()["leases"], 1)
        self.od.release(lease)
        self.assertEqual(self.od.model_status("a"), {"value": "loaded"})
        self.assertEqual(self.od.state()["phase"], "ready")
        self.clock.advance(299)
        self.od.tick()
        time.sleep(0.05)
        self.assertEqual(self.unloads(), [])
        self.clock.advance(2)
        self.od.tick()
        wait_for(lambda: self.unloads())
        self.assertEqual(self.od.model_status("a"), {"value": "unloaded"})

    def test_state_reports_when_the_model_unloads(self) -> None:
        self.od.release(self.load("a"))
        expires = self.od.state()["expires_at"]
        self.assertEqual(expires, int(self.clock.t + 1.7e9 + 300))

    def test_request_for_the_loaded_model_goes_straight_through(self) -> None:
        self.od.release(self.load("a"))
        lease = self.od.acquire("a")
        self.assertEqual(len(self.starts()), 1)
        self.assertIsNone(self.od.state()["expires_at"])
        self.od.release(lease)

    def test_keep_alive_zero_unloads_right_after_the_answer(self) -> None:
        self.od.release(self.load("a", keep=0))
        wait_for(lambda: self.unloads())

    def test_keep_alive_forever_never_unloads(self) -> None:
        od = self.make(keep_alive_s=sch.FOREVER)
        self.addCleanup(od.shutdown)
        od.release(self.load("a", od=od))
        self.clock.advance(10 * 24 * 3600)
        od.tick()
        time.sleep(0.05)
        self.assertEqual(self.unloads(), [])

    def test_idle_unload_disabled_by_setting_but_request_unload_still_works(self) -> None:
        od = self.make(idle_unload=False)
        self.addCleanup(od.shutdown)
        od.release(self.load("a", od=od))
        self.clock.advance(24 * 3600)
        od.tick()
        time.sleep(0.05)
        self.assertEqual(self.unloads(), [])
        self.assertTrue(od.request_unload("a"))
        wait_for(lambda: self.unloads())

    def test_a_new_request_cancels_the_timer(self) -> None:
        self.od.release(self.load("a"))
        lease = self.od.acquire("a")
        self.clock.advance(1000)
        self.od.tick()
        time.sleep(0.05)
        self.assertEqual(self.unloads(), [])
        self.od.release(lease)
        self.clock.advance(301)
        self.od.tick()
        wait_for(lambda: self.unloads())

    def test_keep_alive_of_the_request_is_used_for_the_timer(self) -> None:
        lease = self.load("a", keep=10)
        self.od.release(lease)
        self.clock.advance(11)
        self.od.tick()
        wait_for(lambda: self.unloads())

    def test_swap_waits_until_the_loaded_model_is_released(self) -> None:
        lease = self.load("a")
        b = Caller(self.od, "b")
        time.sleep(0.1)
        self.assertEqual(self.unloads(), [])
        self.od.release(lease)
        wait_for(lambda: len(self.starts()) == 2)
        self.assertEqual(self.loader.calls[-2:], [("unload", "a"), ("start", "b")])
        self.loader.finish_load("b")
        b.thread.join(5)
        self.assertIsNotNone(b.result)
        self.od.release(b.result)

    def test_requests_for_the_loaded_model_queue_behind_a_pending_swap(self) -> None:
        lease_a = self.load("a")
        b = Caller(self.od, "b")
        wait_for(lambda: self.od.state()["queued"] == 1)
        a2 = Caller(self.od, "a")
        wait_for(lambda: self.od.state()["queued"] == 2)
        self.od.release(lease_a)
        wait_for(lambda: ("start", "b") in self.loader.calls)
        self.loader.finish_load("b")
        b.thread.join(5)
        self.assertIsNotNone(b.result)
        self.assertIsNone(a2.result, "a second request for a must wait behind the swap")
        self.od.release(b.result)
        wait_for(lambda: self.starts().count(("start", "a")) == 2)
        self.assertEqual(
            [c for c in self.loader.calls if c[0] in ("start", "unload")],
            [("start", "a"), ("unload", "a"), ("start", "b"), ("unload", "b"), ("start", "a")],
        )
        self.loader.finish_load("a")
        a2.thread.join(5)
        self.assertIsNotNone(a2.result)
        self.od.release(a2.result)

    def test_failed_load_fails_its_requests_and_the_next_model_loads(self) -> None:
        a = Caller(self.od, "a")
        wait_for(lambda: ("start", "a") in self.loader.calls)
        self.loader.fail_load("a", "There is not enough video memory.")
        a.thread.join(5)
        self.assertIsInstance(a.error, sch.LoadFailed)
        self.assertIn("video memory", str(a.error))
        self.assertEqual(self.od.model_status("a"), {"value": "unloaded", "failed": True})
        b = Caller(self.od, "b")
        wait_for(lambda: ("start", "b") in self.loader.calls)
        self.assertLess(self.loader.calls.index(("unload", "a")), self.loader.calls.index(("start", "b")))
        self.loader.finish_load("b")
        b.thread.join(5)
        self.assertIsNotNone(b.result)
        self.od.release(b.result)

    def test_failed_start_fails_the_request(self) -> None:
        self.loader.start_error = "Strata's setup is updating model files."
        with self.assertRaises(sch.LoadFailed) as caught:
            self.od.acquire("a")
        self.assertIn("updating model files", str(caught.exception))

    def test_full_queue_refuses_at_once(self) -> None:
        od = self.make(max_queue=1)
        self.addCleanup(od.shutdown)
        first = Caller(od, "a")
        wait_for(lambda: ("start", "a") in self.loader.calls)
        with self.assertRaises(sch.Busy):
            od.acquire("b")
        self.loader.finish_load("a")
        first.thread.join(5)
        od.release(first.result)

    def test_a_client_that_goes_away_leaves_the_queue(self) -> None:
        gone = [False]
        caller = Caller(self.od, "a", cancelled=lambda: gone[0])
        wait_for(lambda: ("start", "a") in self.loader.calls)
        gone[0] = True
        caller.thread.join(5)
        self.assertIsInstance(caller.error, sch.Cancelled)
        self.assertEqual(self.od.state()["queued"], 0)
        self.loader.finish_load("a")
        wait_for(lambda: self.od.model_status("a") == {"value": "loaded"})

    def test_load_timeout_refuses_the_request_but_the_load_goes_on(self) -> None:
        od = self.make(load_timeout_s=60)
        self.addCleanup(od.shutdown)
        caller = Caller(od, "a")
        wait_for(lambda: ("start", "a") in self.loader.calls)
        self.clock.advance(61)
        caller.thread.join(5)
        self.assertIsInstance(caller.error, sch.LoadTimeout)
        self.assertEqual(od.model_status("a"), {"value": "loading"})
        self.loader.finish_load("a")
        again = Caller(od, "a")
        again.thread.join(5)
        self.assertIsNotNone(again.result)
        od.release(again.result)

    def test_model_loaded_from_the_web_ui_is_adopted_and_idles_out(self) -> None:
        self.loader._active = "a"
        self.loader.running = True
        self.loader.states["a"] = "starting"
        self.od.tick()
        self.assertEqual(self.od.model_status("a"), {"value": "loading"})
        self.loader.finish_load("a")
        self.od.tick()
        self.assertEqual(self.od.model_status("a"), {"value": "loaded"})
        self.clock.advance(301)
        self.od.tick()
        wait_for(lambda: self.unloads())

    def test_request_unload_waits_for_the_leases(self) -> None:
        lease = self.load("a")
        self.assertTrue(self.od.request_unload("a"))
        time.sleep(0.1)
        self.assertEqual(self.unloads(), [])
        self.od.release(lease)
        wait_for(lambda: self.unloads())

    def test_request_unload_of_another_model_is_refused(self) -> None:
        self.od.release(self.load("a"))
        self.assertFalse(self.od.request_unload("b"))

    def test_strata_port_in_use_postpones_the_unload(self) -> None:
        activity = {"in_flight": 0, "last_request_at": None}
        od = self.make(fetch_activity=lambda: {"activity": dict(activity)})
        self.addCleanup(od.shutdown)
        od.release(self.load("a", od=od))
        activity["in_flight"] = 1
        self.clock.advance(301)
        od.tick()
        time.sleep(0.05)
        self.assertEqual(self.unloads(), [])
        activity["in_flight"] = 0
        self.clock.advance(301)
        od.tick()
        wait_for(lambda: self.unloads())

    def test_unreachable_model_is_unloaded_and_started_again(self) -> None:
        self.od.release(self.load("a"))
        self.od.mark_unreachable("a")
        caller = Caller(self.od, "a")
        wait_for(lambda: self.starts().count(("start", "a")) == 2)
        self.assertLess(self.loader.calls.index(("unload", "a")), len(self.loader.calls) - 1)
        self.loader.finish_load("a")
        caller.thread.join(5)
        self.assertIsNotNone(caller.result)
        self.od.release(caller.result)

    def test_shutdown_fails_the_waiting_requests(self) -> None:
        caller = Caller(self.od, "a")
        wait_for(lambda: ("start", "a") in self.loader.calls)
        self.od.shutdown()
        caller.thread.join(5)
        self.assertIsInstance(caller.error, sch.ShuttingDown)
        with self.assertRaises(sch.ShuttingDown):
            self.od.acquire("b")


if __name__ == "__main__":
    unittest.main()
