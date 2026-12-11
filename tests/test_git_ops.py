"""Integration tests for git commit/promote helpers (real git, temp repos)."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from booklib import gitpub  # noqa: E402


def git(cwd, *args, check=True):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=check)


class GitOpsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.origin = root / "origin.git"
        subprocess.run(["git", "init", "--bare", str(self.origin)], check=True, capture_output=True)

        self.work = root / "work"
        subprocess.run(["git", "clone", str(self.origin), str(self.work)], check=True, capture_output=True)
        git(self.work, "config", "user.name", "Test")
        git(self.work, "config", "user.email", "test@example.com")

        git(self.work, "checkout", "-b", "main")
        (self.work / "a.txt").write_text("a")
        git(self.work, "add", "a.txt")
        git(self.work, "commit", "-m", "initial")
        git(self.work, "push", "-u", "origin", "main")

        git(self.work, "checkout", "-b", "staging")
        (self.work / "b.txt").write_text("b")
        git(self.work, "add", "b.txt")
        git(self.work, "commit", "-m", "staging work")
        git(self.work, "push", "-u", "origin", "staging")
        git(self.work, "checkout", "main")

    def test_commit_paths_stages_only_given_paths(self):
        (self.work / "c.txt").write_text("c")
        (self.work / "unrelated.txt").write_text("u")
        result = gitpub.commit_paths(self.work, [self.work / "c.txt"], "add c")
        self.assertTrue(result["committed"])
        self.assertFalse(result["pushed"])
        committed = git(self.work, "show", "--name-only", "--pretty=format:", "HEAD").stdout.split()
        self.assertEqual(committed, ["c.txt"])
        status = git(self.work, "status", "--porcelain").stdout
        self.assertIn("unrelated.txt", status)  # left uncommitted

    def test_commit_paths_reports_nothing_to_commit(self):
        result = gitpub.commit_paths(self.work, [self.work / "a.txt"], "no change")
        self.assertFalse(result["committed"])

    def test_promote_merges_and_pushes(self):
        result = gitpub.promote(self.work, source="staging", target="main", push=True)
        self.assertTrue(result["pushed"])
        published = subprocess.run(
            ["git", "--git-dir", str(self.origin), "show", "main:b.txt"],
            capture_output=True, text=True,
        )
        self.assertEqual(published.stdout, "b")

    def test_promote_refuses_dirty_tree(self):
        (self.work / "dirty.txt").write_text("d")
        with self.assertRaises(RuntimeError):
            gitpub.promote(self.work, push=False)

    def test_restore_worktree_reverts_tracked_deletion(self):
        (self.work / "a.txt").unlink()
        self.assertEqual(gitpub.repo_status(self.work)["count"], 1)
        result = gitpub.restore_worktree(self.work)
        self.assertTrue((self.work / "a.txt").exists())
        self.assertFalse(result["after"]["dirty"])

    def test_promote_rejects_same_branch(self):
        with self.assertRaises(ValueError):
            gitpub.promote(self.work, source="main", target="main")


if __name__ == "__main__":
    unittest.main()
