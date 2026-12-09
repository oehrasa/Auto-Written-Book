"""Tests for cross-platform settings, health checks and the disk cache."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from booklib import cache, config, health, settings  # noqa: E402

_ISOLATE = ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "APPDATA", "LOCALAPPDATA", "HOME", "USERPROFILE")


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        env = {name: str(self.tmp) for name in _ISOLATE}
        self._env = patch.dict(os.environ, env)
        self._env.start()
        self.addCleanup(self._env.stop)
        for name in ("AWB_MAX_BASE_NAME", "AWB_DATA_REPO", "ASHURBANIPAL_REPO", "MY_TEST_VAR"):
            os.environ.pop(name, None)

    def _write_user_config(self, text: str) -> Path:
        path = settings.user_config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_defaults(self):
        cfg = settings.load_config()
        self.assertEqual(settings.get(cfg, "limits.max_base_name"), 22)
        self.assertEqual(settings.get(cfg, "submission.base_branch"), "staging")
        self.assertIsInstance(settings.get(cfg, "paths.data_repo"), Path)

    def test_user_config_overrides_defaults(self):
        self._write_user_config("[limits]\nmax_base_name = 30\n")
        self.assertEqual(settings.get(settings.load_config(), "limits.max_base_name"), 30)

    def test_explicit_config_overrides_user_config(self):
        self._write_user_config("[limits]\nmax_base_name = 30\n")
        explicit = self.tmp / "explicit.toml"
        explicit.write_text("[limits]\nmax_base_name = 40\n", encoding="utf-8")
        cfg = settings.load_config(config_path=explicit)
        self.assertEqual(settings.get(cfg, "limits.max_base_name"), 40)

    def test_env_overrides_files(self):
        self._write_user_config("[limits]\nmax_base_name = 30\n")
        os.environ["AWB_MAX_BASE_NAME"] = "45"
        self.assertEqual(settings.get(settings.load_config(), "limits.max_base_name"), 45)

    def test_relative_paths_resolve_against_config_file(self):
        self._write_user_config('[paths]\ndata_repo = "library"\n')
        cfg = settings.load_config()
        self.assertEqual(settings.get(cfg, "paths.data_repo"), (self.tmp / "awb" / "library").resolve())

    def test_env_var_expansion_both_styles(self):
        os.environ["MY_TEST_VAR"] = str(self.tmp)
        for value in ("$MY_TEST_VAR/books", "${MY_TEST_VAR}/books", "%MY_TEST_VAR%/books"):
            self._write_user_config(f'[paths]\ndata_repo = "{value}"\n')
            cfg = settings.load_config()
            self.assertEqual(settings.get(cfg, "paths.data_repo"), (self.tmp / "books").resolve())

    def test_write_default_config_roundtrips(self):
        path = settings.write_default_config(self.tmp / "config.toml")
        cfg = settings.load_config(config_path=path)
        self.assertEqual(settings.get(cfg, "limits.pages_per_book"), 100)

    def test_default_data_repo_prefers_a_real_clone(self):
        with tempfile.TemporaryDirectory() as d:
            empty = Path(d) / "empty"
            empty.mkdir()
            real = Path(d) / "real"
            (real / ".git").mkdir(parents=True)
            self.assertEqual(settings.default_data_repo([empty, real]), real.resolve())
            self.assertEqual(settings.default_data_repo([empty]), empty.resolve())

    def test_user_config_dir_per_platform(self):
        path = settings.user_config_path()
        if os.name == "nt":
            self.assertEqual(path, self.tmp / "awb" / "config.toml")
        elif sys.platform == "darwin":
            self.assertIn("Application Support", str(path))
        else:
            self.assertEqual(path, self.tmp / "awb" / "config.toml")


class HealthTests(unittest.TestCase):
    def test_python_and_module_checks(self):
        self.assertTrue(health.check_python().ok)
        self.assertTrue(health.check_module("rich").ok)
        self.assertFalse(health.check_module("definitely_not_a_module").ok)

    def test_data_repo_missing(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(health.check_data_repo(Path(d) / "nope").ok)
            self.assertFalse(health.check_data_repo(Path(d)).ok)  # exists but not a git repo

    def test_run_checks_shape(self):
        checks = health.run_checks()
        self.assertTrue(any(c.name == "python>=3.10" for c in checks))

    def test_exit_code_only_cares_about_required(self):
        self.assertEqual(health.exit_code([health.Check("a", True, "", True), health.Check("b", False, "", False)]), 0)
        self.assertEqual(health.exit_code([health.Check("a", False, "", True)]), 1)


class CacheTests(unittest.TestCase):
    def test_set_get_expire_clear(self):
        with tempfile.TemporaryDirectory() as d:
            disk = cache.DiskCache(Path(d), ttl_seconds=3600)
            self.assertIsNone(disk.get("missing"))
            disk.set("k", {"v": 1})
            self.assertEqual(disk.get("k"), {"v": 1})
            self.assertEqual(disk.clear(), 1)
            self.assertIsNone(disk.get("k"))

    def test_expired_entry_is_dropped(self):
        with tempfile.TemporaryDirectory() as d:
            disk = cache.DiskCache(Path(d), ttl_seconds=0)
            disk.set("k", 1)
            disk.ttl_seconds = -1
            self.assertIsNone(disk.get("k"))

    def test_namespace_lives_under_state_dir(self):
        with tempfile.TemporaryDirectory() as d:
            original = config.STATE_DIR
            config.STATE_DIR = Path(d)
            try:
                disk = cache.get_cache("gutendex")
            finally:
                config.STATE_DIR = original
            self.assertEqual(disk.directory, Path(d) / "cache" / "gutendex")

    def test_raw_text_cache_roundtrip_and_stats(self):
        with tempfile.TemporaryDirectory() as d:
            raw = cache.RawTextCache(Path(d), ttl_seconds=3600, max_bytes=10 ** 6)
            self.assertIsNone(raw.get("1", "http://x"))
            raw.set("1", "http://x", "hello book")
            self.assertEqual(raw.get("1", "http://x"), "hello book")
            self.assertIsNone(raw.get("1", "http://other"))
            stats = raw.stats()
            self.assertEqual(stats["count"], 1)
            self.assertGreater(stats["bytes"], 0)
            self.assertEqual(raw.clear(), 1)
            self.assertIsNone(raw.get("1", "http://x"))

    def test_raw_text_cache_expiry_and_eviction(self):
        with tempfile.TemporaryDirectory() as d:
            raw = cache.RawTextCache(Path(d), ttl_seconds=0, max_bytes=10 ** 6)
            raw.set("1", "u", "text")
            raw.ttl_seconds = -1
            self.assertIsNone(raw.get("1", "u"))

            evicting = cache.RawTextCache(Path(d), ttl_seconds=3600, max_bytes=1)
            evicting.set("2", "u2", "some text here")
            self.assertLessEqual(evicting.stats()["count"], 1)


if __name__ == "__main__":
    unittest.main()
