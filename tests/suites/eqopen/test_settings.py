"""Settings persistence and validation."""
from __future__ import annotations

import json
import os
import stat
import unittest

from _support import isolated_env, make_workdir

from equation_editor.eqopen.settings import (
    DEFAULT_ALLOWED_ORIGINS,
    OpenSettings,
    SettingsError,
    SettingsStore,
    atomic_write_text,
    config_dir,
    runtime_dir,
)


class TestSettings(unittest.TestCase):
    def test_defaults(self):
        settings = OpenSettings()
        self.assertEqual(settings.open_mode, "panel")
        self.assertEqual(settings.host, "127.0.0.1")
        self.assertEqual(settings.port, 8000)
        self.assertEqual(settings.token_ttl, 900)
        self.assertTrue(settings.reuse_instance)
        self.assertEqual(settings.to_dict()["allowedOrigins"], list(DEFAULT_ALLOWED_ORIGINS))

    def test_round_trip_through_store(self):
        workdir = make_workdir(self)
        with isolated_env(workdir):
            store = SettingsStore()
            self.assertEqual(store.get_open_mode(), "panel")
            saved = store.set_open_mode("window")
            self.assertEqual(saved.open_mode, "window")
            self.assertEqual(store.load().open_mode, "window")
            self.assertTrue(store.path.exists())
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(store.path.stat().st_mode), 0o600)
            updated = store.update(port=9123, tokenTtl=600, reuseInstance=False)
            self.assertEqual(updated.port, 9123)
            self.assertEqual(updated.token_ttl, 600)
            self.assertFalse(updated.reuse_instance)
            data = json.loads(store.path.read_text(encoding="utf-8"))
            self.assertEqual(data["openMode"], "window")
            self.assertEqual(data["port"], 9123)

    def test_invalid_values_raise_with_key(self):
        cases = [
            ({"openMode": "fullscreen"}, "openMode"),
            ({"port": 0}, "port"),
            ({"port": 70000}, "port"),
            ({"port": "8000"}, "port"),
            ({"port": True}, "port"),
            ({"tokenTtl": 5}, "tokenTtl"),
            ({"reuseInstance": "yes"}, "reuseInstance"),
            ({"host": ""}, "host"),
            ({"host": "bad host"}, "host"),
            ({"allowedOrigins": "http://localhost"}, "allowedOrigins"),
        ]
        for data, key in cases:
            with self.assertRaises(SettingsError, msg=repr(data)) as ctx:
                OpenSettings.from_dict(data)
            self.assertEqual(ctx.exception.key, key)
        with self.assertRaises(SettingsError):
            OpenSettings.from_dict([])  # type: ignore[arg-type]

    def test_unknown_keys_are_preserved(self):
        settings = OpenSettings.from_dict({"openMode": "window", "futureOption": {"a": 1}})
        self.assertEqual(settings.extra, {"futureOption": {"a": 1}})
        self.assertEqual(settings.to_dict()["futureOption"], {"a": 1})

    def test_corrupt_file_is_reported(self):
        workdir = make_workdir(self)
        with isolated_env(workdir):
            store = SettingsStore(workdir / "settings.json")
            atomic_write_text(store.path, "{not json")
            with self.assertRaises(SettingsError):
                store.load()
            with self.assertRaises(SettingsError):
                store.set_open_mode("bad")

    def test_environment_overrides_and_web_base(self):
        workdir = make_workdir(self)
        with isolated_env(workdir):
            self.assertEqual(config_dir(), workdir / "config")
            self.assertEqual(runtime_dir(), workdir / "run")
            store = SettingsStore()
            self.assertEqual(store.web_base(OpenSettings(host="::1", port=8123)), "http://[::1]:8123")
            self.assertEqual(store.web_base(OpenSettings(host="127.0.0.1", port=8000)), "http://127.0.0.1:8000")
            self.assertTrue(store.web_base().startswith("http://127.0.0.1:"))

    def test_atomic_write_replaces_content(self):
        workdir = make_workdir(self)
        target = workdir / "nested" / "file.txt"
        atomic_write_text(target, "first\n")
        atomic_write_text(target, "second\n")
        self.assertEqual(target.read_text(encoding="utf-8"), "second\n")
        self.assertEqual([p.name for p in target.parent.iterdir()], ["file.txt"])


if __name__ == "__main__":
    unittest.main()
