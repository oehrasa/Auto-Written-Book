"""Fuzz-ish tests: the submission validator must never crash on hostile input
and must never accept a bundle we deliberately broke."""
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from booklib import submission_rules, submit  # noqa: E402

RAW = ("The Project Gutenberg eBook of Emma\n\n"
       "*** START OF THE PROJECT GUTENBERG EBOOK EMMA ***\n"
       "Chapter One\n\nEmma Woodhouse, handsome, clever, and rich.\n" * 30)


class SubmissionFuzzTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _bundle(self, name: str) -> Path:
        directory = self.root / "submissions" / name
        directory.mkdir(parents=True)
        raw = RAW.encode()
        (directory / "raw.txt").write_bytes(raw)
        (directory / "submission.json").write_text(json.dumps(submit.build_metadata("158", raw)), encoding="utf-8")
        return directory

    def test_deliberately_broken_bundles_are_rejected(self):
        rng = random.Random(2026)
        breakers = [
            lambda d, m: m.__setitem__("source", rng.choice(["", "wat", "../x"])),
            lambda d, m: m.__setitem__("source_id", rng.choice(["", "abc", "1; drop", "../../etc"])),
            lambda d, m: m.__setitem__("license", rng.choice(["", "proprietary", None])),
            lambda d, m: m.__setitem__("source_url", rng.choice(["", "https://evil.example/x", "file:///etc/passwd"])),
            lambda d, m: m.__setitem__("attestation", rng.choice([False, "true", 1, None])),
            lambda d, m: m.__setitem__("content_sha256", rng.choice(["", "0" * 63, "A" * 64, 5])),
            lambda d, m: (d / "raw.txt").write_bytes(b"tampered"),
            lambda d, m: (d / "extra.sh").write_text("#!/bin/sh\necho pwned"),
            lambda d, m: (d / "raw.txt").write_bytes(("hello\x00\u202e world\n" * 50).encode()),
            lambda d, m: m.pop("schema_version", None),
        ]
        for i in range(150):
            directory = self._bundle(f"case-{i}")
            metadata = json.loads((directory / "submission.json").read_text(encoding="utf-8"))
            for breaker in rng.sample(breakers, rng.randint(1, 3)):
                breaker(directory, metadata)
            (directory / "submission.json").write_text(json.dumps(metadata), encoding="utf-8")

            problems = submission_rules.validate_submission_dir(directory)
            self.assertIsInstance(problems, list, i)
            self.assertTrue(all(isinstance(p, str) for p in problems), i)
            self.assertTrue(problems, f"mutation {i} was accepted")

    def test_validate_raw_text_never_raises(self):
        rng = random.Random(7)
        for _ in range(300):
            data = bytes(rng.randrange(256) for _ in range(rng.randint(0, 300)))
            problems = submission_rules.validate_raw_text(data)
            self.assertIsInstance(problems, list)
            self.assertTrue(all(isinstance(p, str) for p in problems))

    def test_validate_metadata_never_raises(self):
        rng = random.Random(8)
        values = [None, 1, "x", [], {}, {"schema_version": "x"}, {"source": ["a"]},
                  {"attestation": "yes"}, {"content_sha256": "z" * 64}]
        for _ in range(300):
            candidate = rng.choice(values)
            if isinstance(candidate, dict) and rng.random() < 0.5:
                candidate = dict(candidate)
                candidate[str(rng.randrange(10))] = rng.choice(values)
            problems = submission_rules.validate_metadata(candidate)
            self.assertIsInstance(problems, list)
            self.assertTrue(all(isinstance(p, str) for p in problems))

    def test_valid_bundle_still_accepted(self):
        self.assertEqual(submission_rules.validate_submission_dir(self._bundle("valid")), [])


if __name__ == "__main__":
    unittest.main()
