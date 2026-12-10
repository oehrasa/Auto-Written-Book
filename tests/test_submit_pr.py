"""Tests for submission PR planning: fork preflight and idempotent reruns."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from booklib import submit  # noqa: E402


class FakeRunner:
    """Minimal subprocess.run stand-in that records commands."""

    def __init__(self, existing_pr: str | None = None):
        self.calls = []
        self.existing_pr = existing_pr

    def __call__(self, command, **kwargs):
        self.calls.append(list(command))
        if command[:3] == ["gh", "pr", "list"]:
            return SimpleNamespace(returncode=0, stdout=self.existing_pr or "", stderr="")
        return SimpleNamespace(returncode=0, stdout="", stderr="")


def make_bundle(root: Path) -> Path:
    directory = root / "submissions" / "2026-example"
    directory.mkdir(parents=True)
    raw = ("A real public-domain book line.\n" * 50).encode("utf-8")
    (directory / "raw.txt").write_bytes(raw)
    (directory / "submission.json").write_text(json.dumps(submit.build_metadata("158", raw)), encoding="utf-8")
    return directory


class ForkPreflightTests(unittest.TestCase):
    def test_fork_ok(self):
        with patch.object(submit, "_origin_owner", return_value="tester"), \
                patch.object(submit, "_github_login", return_value="tester"):
            self.assertEqual(submit.check_fork(Path("/repo")), (True, ""))

    def test_origin_is_upstream(self):
        with patch.object(submit, "_origin_owner", return_value="oehrasa"), \
                patch.object(submit, "_github_login", return_value="tester"):
            ok, message = submit.check_fork(Path("/repo"))
        self.assertFalse(ok)
        self.assertIn("fork", message.lower())

    def test_origin_is_someone_else(self):
        with patch.object(submit, "_origin_owner", return_value="other"), \
                patch.object(submit, "_github_login", return_value="tester"):
            ok, message = submit.check_fork(Path("/repo"))
        self.assertFalse(ok)
        self.assertIn("other", message)

    def test_no_origin(self):
        with patch.object(submit, "_origin_owner", return_value=None):
            ok, _ = submit.check_fork(Path("/repo"))
        self.assertFalse(ok)

    def test_no_gh_login(self):
        with patch.object(submit, "_origin_owner", return_value="tester"), \
                patch.object(submit, "_github_login", return_value=None):
            ok, message = submit.check_fork(Path("/repo"))
        self.assertFalse(ok)
        self.assertIn("gh auth", message)


class OpenPrTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name)
        self.directory = make_bundle(self.repo)

    def test_plan_reuses_existing_branch(self):
        runner = FakeRunner()
        with patch.object(submit, "_branch_exists", return_value=True):
            plan = submit.open_pr(self.directory, confirm=False, runner=runner)
        self.assertEqual(plan.commands[0][:3], ["git", "-C", str(self.repo)])
        self.assertEqual(plan.commands[0][3:], ["checkout", submit.branch_name(self.directory)])
        self.assertNotIn("-b", plan.commands[0])

    def test_plan_creates_branch_when_missing(self):
        runner = FakeRunner()
        with patch.object(submit, "_branch_exists", return_value=False):
            plan = submit.open_pr(self.directory, confirm=False, runner=runner)
        self.assertIn("-b", plan.commands[1])

    def test_confirm_reports_existing_pr_without_creating_another(self):
        runner = FakeRunner(existing_pr="https://github.com/o/r/pull/9")
        with patch.object(submit, "_branch_exists", return_value=True), \
                patch.object(submit, "check_fork", return_value=(True, "")), \
                patch.object(submit, "_origin_owner", return_value="tester"):
            plan = submit.open_pr(self.directory, confirm=True, runner=runner)
        self.assertEqual(plan.existing_pr_url, "https://github.com/o/r/pull/9")
        self.assertFalse(any(call[:3] == ["gh", "pr", "create"] for call in runner.calls))

    def test_confirm_creates_pr_when_none_exists(self):
        runner = FakeRunner(existing_pr=None)
        with patch.object(submit, "_branch_exists", return_value=True), \
                patch.object(submit, "check_fork", return_value=(True, "")), \
                patch.object(submit, "_origin_owner", return_value="tester"):
            submit.open_pr(self.directory, confirm=True, runner=runner)
        self.assertTrue(any(call[:3] == ["gh", "pr", "create"] for call in runner.calls))

    def test_confirm_refuses_when_fork_is_wrong(self):
        with patch.object(submit, "_branch_exists", return_value=True), \
                patch.object(submit, "check_fork", return_value=(False, "fork it first")):
            with self.assertRaises(submit.SubmissionError):
                submit.open_pr(self.directory, confirm=True, runner=FakeRunner())


if __name__ == "__main__":
    unittest.main()
