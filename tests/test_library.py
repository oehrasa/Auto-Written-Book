"""Tests for duplicate detection, library maintenance and the import queue."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from booklib import config, dedupe, library, manifest, queue  # noqa: E402


def _make_book(repo: Path, group: str, name: str, text: str, **meta):
    path = repo / group / f"{name}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    manifest.write_book_metadata(path, {"title": name, **meta})
    return path


class DedupeTests(unittest.TestCase):
    def test_normalized_hash_ignores_case_and_spacing(self):
        self.assertEqual(dedupe.text_hash("Hello   World\r\n"), dedupe.text_hash("hello world"))

    def test_find_by_hash_and_title(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            _make_book(repo, "Group", "Overlord V1P", "the same text", author="Maruyama")
            _make_book(repo, "Group", "Other V1P", "different text")
            content_hash = dedupe.text_hash("the  SAME text")
            path = repo / "Group" / "Overlord V1P.txt"
            manifest.write_book_metadata(path, {
                "title": "Overlord", "content_sha256": content_hash,
            })

            self.assertEqual(dedupe.find_by_hash(content_hash, repo), [path])
            matches = dedupe.find_by_title("Overlord", repo)
            self.assertEqual(matches[0][1], path)

    def test_duplicate_report(self):
        with tempfile.TemporaryDirectory() as d:
            report = dedupe.duplicate_report("some text", "Title", Path(d))
            self.assertEqual(report["content_sha256"], dedupe.text_hash("some text"))
            self.assertEqual(report["exact"], [])


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name) / "library"
        self.repo.mkdir()
        self.state = Path(self._tmp.name) / "state"

    def test_list_and_search(self):
        _make_book(self.repo, "Overlord", "Overlord V1P", "abc", author="Maruyama")
        _make_book(self.repo, "DanMachi", "DanMachi V1P", "def", author="Omori")
        books = library.list_books(self.repo)
        self.assertEqual(len(books), 2)
        self.assertEqual([b.group for b in library.search_books("danmachi", self.repo)], ["DanMachi"])
        self.assertEqual(len(library.search_books("maruyama", self.repo)), 1)

    def test_reserved_dirs_are_not_books(self):
        _make_book(self.repo, "Overlord", "Overlord V1P", "abc")
        (self.repo / "submissions" / "x").mkdir(parents=True)
        (self.repo / "submissions" / "x" / "raw.txt").write_text("raw", encoding="utf-8")
        self.assertEqual([b.group for b in library.list_books(self.repo)], ["Overlord"])

    def test_delete_backs_up_then_restore(self):
        path = _make_book(self.repo, "Overlord", "Overlord V1P", "abc")
        backups = library.delete_book(path, self.repo, state_dir=self.state)
        self.assertFalse(path.exists())
        self.assertEqual(len(backups), 2)
        restored = library.restore_backup(backups[0], self.repo)
        self.assertEqual(restored, path)
        self.assertTrue(path.exists())

    def test_delete_refuses_outside_repo(self):
        with tempfile.TemporaryDirectory() as other:
            path = Path(other) / "x.txt"
            path.write_text("x")
            with self.assertRaises(ValueError):
                library.delete_book(path, self.repo)

    def test_renumber_group_compacts_gaps(self):
        for number in (5, 1, 3):
            _make_book(self.repo, "Overlord", f"Overlord V{number}P", f"text {number}")
        library.renumber_group("Overlord", self.repo)
        names = sorted(p.name for p in (self.repo / "Overlord").glob("*.txt"))
        self.assertEqual(names, ["Overlord V1P.txt", "Overlord V2P.txt", "Overlord V3P.txt"])
        self.assertEqual(len(list((self.repo / "Overlord").glob("*.meta.json"))), 3)

    def test_rename_group(self):
        _make_book(self.repo, "Old", "Old V1P", "abc")
        library.rename_group("Old", "New", self.repo)
        self.assertTrue((self.repo / "New" / "Old V1P.txt").exists())
        with self.assertRaises(FileExistsError):
            (self.repo / "Other").mkdir()
            library.rename_group("New", "Other", self.repo)

    def test_rebuild_index_skips_reserved_dirs(self):
        _make_book(self.repo, "Overlord", "Overlord V1P", "abc")
        (self.repo / "submissions" / "x").mkdir(parents=True)
        (self.repo / "submissions" / "x" / "raw.txt").write_text("raw", encoding="utf-8")
        original = manifest.MANIFEST_PATH
        manifest.MANIFEST_PATH = self.repo / "index.json"
        try:
            count = library.rebuild_index(self.repo)
        finally:
            manifest.MANIFEST_PATH = original
        self.assertEqual(count, 1)


class QueueTests(unittest.TestCase):
    def test_queue_lifecycle_and_persistence(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "queue.json"
            q = queue.ImportQueue(path)
            item = q.add("gutenberg", "158", group="Classics", base="Emma")
            self.assertEqual(q.add("gutenberg", "158")["id"], item["id"])  # no duplicate
            self.assertEqual(len(q.by_status(queue.PENDING)), 1)

            q.mark(item["id"], queue.RUNNING)
            q.mark(item["id"], queue.FAILED, error="network")
            self.assertEqual(q.next_pending(), None)
            self.assertEqual(q.retry_failed(), 1)
            self.assertEqual(q.next_pending()["id"], item["id"])

            q.mark(item["id"], queue.DONE)
            self.assertEqual(q.clear(queue.DONE), 1)

            reloaded = queue.ImportQueue(path)
            self.assertEqual(reloaded.items, [])

    def test_invalid_status_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            q = queue.ImportQueue(Path(d) / "q.json")
            item = q.add("pdf", "a.pdf")
            with self.assertRaises(ValueError):
                q.mark(item["id"], "bogus")

    def test_default_path_uses_state_dir(self):
        with tempfile.TemporaryDirectory() as d:
            original = config.STATE_DIR
            config.STATE_DIR = Path(d)
            try:
                q = queue.ImportQueue()
            finally:
                config.STATE_DIR = original
            self.assertEqual(q.path, Path(d) / "import_queue.json")


if __name__ == "__main__":
    unittest.main()
