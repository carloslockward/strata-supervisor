"""Unit tests for the on-demand names and key checks (web/models_api.py). Run from the repo root:
python3 -m unittest discover -s test/python
"""

from __future__ import annotations

import sys
import unittest
from email.message import Message
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "backend"))

from strata_webui.strata import scheduler  # noqa: E402
from strata_webui.web import models_api  # noqa: E402


class StubStore:
    def __init__(self, names: list[str]) -> None:
        self._names = names

    def names(self) -> list[str]:
        return list(self._names)


class StubOnDemand:
    def __init__(self, loaded: str | None = None) -> None:
        self._loaded = loaded

    def loaded_name(self) -> str | None:
        return self._loaded


def app_with(names: list[str], loaded: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(store=StubStore(names), on_demand=StubOnDemand(loaded), served_cache={},
                           report=SimpleNamespace(port=1, api_key="k" * 24, can_load=True))


def headers(**fields: str) -> Message:
    """Request headers as http.server gives them: names are case-insensitive."""
    message = Message()
    for name, value in fields.items():
        message[name.replace("_", "-")] = value
    return message


class KeyTest(unittest.TestCase):
    def test_bearer_and_x_api_key(self) -> None:
        key = "k" * 24
        self.assertTrue(models_api.authorized(headers(Authorization=f"Bearer {key}"), key))
        self.assertTrue(models_api.authorized(headers(authorization=f"bearer {key}"), key))
        self.assertTrue(models_api.authorized(headers(x_api_key=key), key))

    def test_wrong_or_missing_key_is_refused(self) -> None:
        key = "k" * 24
        self.assertFalse(models_api.authorized(headers(), key))
        self.assertFalse(models_api.authorized(headers(Authorization="Bearer nope"), key))
        self.assertFalse(models_api.authorized(headers(x_api_key=key + "x"), key))

    def test_no_key_set_admits_everyone_as_strata_does(self) -> None:
        self.assertTrue(models_api.authorized(headers(), None))
        self.assertTrue(models_api.authorized(headers(), ""))


class ResolveTest(unittest.TestCase):
    def test_configured_names_exact_and_without_regard_to_case(self) -> None:
        app = app_with(["qwen4-fast", "Other"])
        self.assertEqual(models_api.resolve(app, "qwen4-fast"), models_api.Target("qwen4-fast"))
        self.assertEqual(models_api.resolve(app, "other"), models_api.Target("Other"))

    def test_two_names_that_differ_only_in_case_need_the_exact_one(self) -> None:
        app = app_with(["Alpha", "alpha"])
        self.assertEqual(models_api.resolve(app, "alpha"), models_api.Target("alpha"))
        with self.assertRaises(scheduler.NotFound) as caught:
            models_api.resolve(app, "ALPHA")
        self.assertIn("more than one", str(caught.exception))

    def test_unknown_name_with_nothing_loaded_is_refused(self) -> None:
        app = app_with(["a", "b"])
        with self.assertRaises(scheduler.NotFound) as caught:
            models_api.resolve(app, "gpt-4")
        self.assertIn("a, b", str(caught.exception))

    def test_unknown_name_goes_to_the_loaded_model(self) -> None:
        app = app_with(["a", "b"], loaded="a")
        self.assertEqual(models_api.resolve(app, "gpt-4"), models_api.Target("a", passthrough=True))

    def test_load_names_must_be_configured(self) -> None:
        app = app_with(["a"])
        self.assertEqual(models_api.resolve_config(app, "A"), "a")
        with self.assertRaises(scheduler.NotFound):
            models_api.resolve_config(app, "gpt-4")


if __name__ == "__main__":
    unittest.main()
