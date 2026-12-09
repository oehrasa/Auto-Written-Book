"""Tests for submission rules and the submit/promote helpers."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from booklib import config, manifest, submission_rules, submit  # noqa: E402

RAW = ("The Project Gutenberg eBook of Emma\n\n*** START OF THE PROJECT GUTENBERG EBOOK EMMA ***\n"
       "Chapter One\n\nEmma Woodhouse, handsome, clever, and rich.\n" * 20)


def make_bundle(repo: Path, raw: bytes = RAW.encode(), gid: str = "158", name: str = "2026-test", **overrides) -> Path:
    directory = repo / "submissions" / name
    directory.mkdir(parents=True)
    (directory / "raw.txt").write_bytes(raw)
    metadata = submit.build_metadata(gid, raw)
    metadata.update(overrides)
    (directory / "submission.json").write_text(json.dumps(metadata), encoding="utf-8")
    return directory


class SubmissionRulesTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name) / "library"
        self.repo.mkdir()

    def test_valid_bundle(self):
        directory = make_bundle(self.repo)
        self.assertEqual(submission_rules.validate_submission_dir(directory), [])

    def test_hash_mismatch(self):
        directory = make_bundle(self.repo)
        (directory / "raw.txt").write_bytes(RAW.encode() + b"extra")
        self.assertTrue(any("content_sha256" in p for p in submission_rules.validate_submission_dir(directory)))

    def test_extra_and_missing_files(self):
        directory = make_bundle(self.repo)
        (directory / "extra.txt").write_text("x")
        self.assertTrue(any("unexpected file" in p for p in submission_rules.validate_submission_dir(directory)))
        (directory / "raw.txt").unlink()
        self.assertTrue(any("missing file" in p for p in submission_rules.validate_submission_dir(directory)))

    def test_bad_metadata_fields(self):
        for override, expected in (
            ({"source": "internet-archive"}, "source"),
            ({"license": "all-rights-reserved"}, "license"),
            ({"source_url": "https://example.com/book"}, "source_url"),
            ({"attestation": False}, "attestation"),
            ({"source_id": "abc"}, "source_id"),
        ):
            directory = make_bundle(self.repo, name=f"case-{expected}", **override)
            problems = submission_rules.validate_submission_dir(directory)
            self.assertTrue(any(expected in p for p in problems), (override, problems))

    def test_control_and_bidi_chars_rejected(self):
        directory = make_bundle(self.repo, raw=("hello\x00\n\u202e world\n" * 30).encode())
        problems = submission_rules.validate_submission_dir(directory)
        self.assertTrue(any("control" in p for p in problems))
        self.assertTrue(any("bidi" in p for p in problems))

    def test_size_limit(self):
        self.assertTrue(submission_rules.validate_raw_text(b"x" * 20, max_bytes=10))

    def test_html_rejected(self):
        self.assertTrue(any("HTML" in p for p in submission_rules.validate_raw_text(b"<html><body>" + b"x" * 300)))


class SubmitTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name) / "library"
        self.repo.mkdir()

    def test_prepare_submission(self):
        raw_file = Path(self._tmp.name) / "pg158.txt"
        raw_file.write_text(RAW, encoding="utf-8")
        original = config.DATA_REPO_DIR
        config.DATA_REPO_DIR = self.repo
        try:
            directory = submit.prepare_submission("158", raw_file=raw_file)
        finally:
            config.DATA_REPO_DIR = original
        self.assertTrue((directory / "raw.txt").exists())
        self.assertEqual(submission_rules.validate_submission_dir(directory), [])

    def test_prepare_normalizes_crlf(self):
        raw_file = Path(self._tmp.name) / "pg158_crlf.txt"
        raw_file.write_bytes(b"line one\r\nline two\r\n" * 50)
        original = config.DATA_REPO_DIR
        config.DATA_REPO_DIR = self.repo
        try:
            directory = submit.prepare_submission("158", raw_file=raw_file)
        finally:
            config.DATA_REPO_DIR = original
        stored = (directory / "raw.txt").read_bytes()
        self.assertNotIn(b"\r", stored)
        self.assertEqual(submission_rules.validate_submission_dir(directory), [])

    def test_prepare_requires_data_repo(self):
        raw_file = Path(self._tmp.name) / "pg.txt"
        raw_file.write_text(RAW, encoding="utf-8")
        original = config.DATA_REPO_DIR
        config.DATA_REPO_DIR = Path(self._tmp.name) / "missing"
        try:
            with self.assertRaises(submit.SubmissionError):
                submit.prepare_submission("158", raw_file=raw_file)
        finally:
            config.DATA_REPO_DIR = original

    def test_verify_provenance(self):
        ok, score = submit.verify_provenance("1", RAW, fetch=lambda gid: RAW)
        self.assertTrue(ok)
        self.assertAlmostEqual(score, 1.0, places=3)
        ok, _ = submit.verify_provenance("1", "a" * 500, fetch=lambda gid: "b" * 500)
        self.assertFalse(ok)

    def test_promote_submission(self):
        directory = make_bundle(self.repo)
        info = {"id": "158", "title": "Emma", "authors": [{"name": "Austen, Jane"}]}
        with patch("gutenberg_scraper.catalog_lookup_by_id", return_value=info):
            target = submit.promote_submission(
                directory, repo_root=self.repo, verify=True, fetch=lambda gid: RAW,
            )
        self.assertTrue(target.exists())
        self.assertFalse(directory.exists())
        metadata = manifest.read_book_metadata(target)
        self.assertEqual(metadata["gutenberg_id"], "158")
        self.assertEqual(metadata["title"], "Emma")
        self.assertEqual(len(manifest.build_manifest(self.repo)), 1)

    def test_promote_rejects_bad_provenance(self):
        directory = make_bundle(self.repo)
        with self.assertRaises(submit.SubmissionError):
            submit.promote_submission(
                directory, repo_root=self.repo, verify=True, fetch=lambda gid: "completely different " * 100,
            )
        self.assertTrue(directory.exists())

    def test_pr_commands_shape(self):
        directory = make_bundle(self.repo)
        commands = submit.pr_commands(directory)
        self.assertEqual(commands[0][:3], ["git", "-C", str(self.repo)])
        self.assertEqual(commands[-1][0], "gh")
        self.assertIn("--base", commands[-1])


if __name__ == "__main__":
    unittest.main()
