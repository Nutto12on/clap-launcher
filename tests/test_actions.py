"""Tests for config loading/validation and action dispatch."""

from __future__ import annotations

import json
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import actions  # noqa: E402
from actions import ActionRunner, ConfigError, describe, load_config  # noqa: E402

HERE = Path(__file__).resolve().parent


def write_cfg(payload: dict, name: str = "_tmp_cfg.json") -> Path:
    path = HERE / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


class TestConfig(unittest.TestCase):
    def test_project_config_loads(self) -> None:
        cfg = load_config()
        self.assertIn("settings", cfg)
        self.assertTrue(cfg["actions"])
        self.assertGreaterEqual(cfg["settings"]["sensitivity_db"], 6)

    def test_defaults_fill_missing_keys(self) -> None:
        path = write_cfg({"actions": {"1": [{"type": "url", "target": "https://example.com"}]}})
        try:
            cfg = load_config(path)
            self.assertEqual(cfg["settings"]["pattern_window_ms"], actions.DEFAULT_CONFIG["settings"]["pattern_window_ms"])
        finally:
            path.unlink(missing_ok=True)

    def test_missing_file_uses_defaults(self) -> None:
        cfg = load_config(HERE / "definitely_missing.json")
        self.assertTrue(cfg["actions"])

    def test_actions_are_not_merged_with_defaults(self) -> None:
        path = write_cfg({"actions": {"2": [{"type": "app", "target": "calc.exe"}]}})
        try:
            cfg = load_config(path)
            self.assertEqual(sorted(cfg["actions"]), ["2"], "removing an action must stick")
        finally:
            path.unlink(missing_ok=True)

    def test_bad_json_is_reported(self) -> None:
        path = HERE / "_tmp_bad.json"
        path.write_text("{oops", encoding="utf-8")
        try:
            with self.assertRaises(ConfigError):
                load_config(path)
        finally:
            path.unlink(missing_ok=True)

    def test_unknown_action_type_rejected(self) -> None:
        path = write_cfg({"actions": {"1": [{"type": "teleport", "target": "moon"}]}})
        try:
            with self.assertRaises(ConfigError):
                load_config(path)
        finally:
            path.unlink(missing_ok=True)

    def test_missing_target_rejected(self) -> None:
        path = write_cfg({"actions": {"1": [{"type": "app", "target": "  "}]}})
        try:
            with self.assertRaises(ConfigError):
                load_config(path)
        finally:
            path.unlink(missing_ok=True)

    def test_non_numeric_key_rejected(self) -> None:
        path = write_cfg({"actions": {"two": [{"type": "app", "target": "notepad.exe"}]}})
        try:
            with self.assertRaises(ConfigError):
                load_config(path)
        finally:
            path.unlink(missing_ok=True)

    def test_empty_actions_rejected(self) -> None:
        with self.assertRaises(ConfigError):
            actions._validate_actions({})


class TestActionRunner(unittest.TestCase):
    def make(self, cfg: dict, **kwargs) -> ActionRunner:
        return ActionRunner(cfg, log=lambda _m: None, **kwargs)

    def test_describe(self) -> None:
        self.assertIn("notepad", describe({"type": "app", "target": "notepad.exe"}))
        self.assertIn("YouTube", describe({"type": "focus", "target": "YouTube"}))
        self.assertIn("LINE.exe", describe({"type": "close", "target": "LINE.exe"}))

    def test_close_accepts_process_name(self) -> None:
        path = write_cfg({"actions": {"4": [{"type": "close", "target": "LINE.exe"}]}})
        try:
            cfg = load_config(path)
            self.assertEqual(cfg["actions"]["4"][0], {"type": "close", "target": "LINE.exe"})
        finally:
            path.unlink(missing_ok=True)

    def test_close_missing_process_reports_failure(self) -> None:
        runner = self.make({"actions": {"4": [{"type": "close", "target": "definitely-not-running.exe"}]}})
        self.assertFalse(runner.run(4))

    def test_known_counts_sorted(self) -> None:
        runner = self.make({"actions": {"3": [{"type": "app", "target": "calc.exe"}],
                                        "1": [{"type": "url", "target": "https://example.com"}]}})
        self.assertEqual(runner.known_counts(), [1, 3])

    def test_unknown_count_is_harmless(self) -> None:
        runner = self.make({"actions": {"1": [{"type": "app", "target": "calc.exe"}]}})
        self.assertFalse(runner.run(5))

    def test_dry_run_does_not_execute(self) -> None:
        runner = self.make({"actions": {"2": [{"type": "app", "target": "notepad.exe"}]}}, dry_run=True)
        calls: list[dict] = []
        runner._execute = lambda action: calls.append(action)  # type: ignore[method-assign]
        self.assertTrue(runner.run(2))
        self.assertEqual(calls, [])

    def test_cmd_action_runs(self) -> None:
        out = HERE / "_tmp_dispatch.txt"
        out.unlink(missing_ok=True)
        runner = self.make({"actions": {"1": [{"type": "cmd", "target": f'echo clap-ok> "{out}"'}]}})
        self.assertTrue(runner.run(1))
        for _ in range(60):  # the shell runs asynchronously
            if out.exists():
                break
            time.sleep(0.05)
        try:
            self.assertTrue(out.exists(), "cmd action did not create the file")
            self.assertEqual(out.read_text().strip(), "clap-ok")
        finally:
            out.unlink(missing_ok=True)

    def test_app_action_passes_args(self) -> None:
        out = HERE / "_tmp_appargs.txt"
        out.unlink(missing_ok=True)
        runner = self.make({"actions": {"1": [{"type": "app", "target": "cmd.exe",
                                              "args": ["/c", f"echo app-args> {out}"]}]}})
        self.assertTrue(runner.run(1))
        for _ in range(60):
            if out.exists():
                break
            time.sleep(0.05)
        try:
            self.assertTrue(out.exists(), "args were not passed to the spawned app")
            self.assertEqual(out.read_text().strip(), "app-args")
        finally:
            out.unlink(missing_ok=True)

    def test_broken_action_does_not_raise(self) -> None:
        runner = self.make({"actions": {"1": [{"type": "app", "target": "C:/nope/missing.exe"}]}})
        self.assertFalse(runner.run(1))


if __name__ == "__main__":
    unittest.main(verbosity=2)
