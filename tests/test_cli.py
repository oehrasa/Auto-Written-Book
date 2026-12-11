"""Tests for the umbrella CLI and the queue runner."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import awb  # noqa: E402
import gutenberg_scraper as gs  # noqa: E402
from booklib import config, queue, queue_runner  # noqa: E402


class CliTests(unittest.TestCase):
    def test_every_subcommand_has_a_handler(self):
        cases = (
            ["pdf"],
            ["backfill"],
            ["health"],
            ["config", "path"],
            ["config", "show"],
            ["library", "list"],
            ["library", "search", "emma"],
            ["library", "delete", "Group/x.txt", "--yes"],
            ["library", "rename-group", "a", "b"],
            ["library", "renumber", "a"],
            ["library", "rebuild-index"],
            ["queue", "add", "gutenberg", "158"],
            ["queue", "list"],
            ["queue", "run"],
            ["queue", "retry"],
            ["queue", "clear"],
            ["cache", "stats"],
            ["cache", "list"],
            ["cache", "prune"],
            ["cache", "clear"],
            ["promote"],
            ["submit", "--gutenberg-id", "1", "--gutenberg-id", "2"],
        )
        for argv in cases:
            namespace = awb.build_parser().parse_args(argv)
            self.assertTrue(callable(namespace.func), argv)

    def test_gutenberg_options_are_forwarded(self):
        with patch("gutenberg_scraper.parse_args", return_value="PARSED") as parse_args, \
                patch("gutenberg_scraper.run") as run:
            awb.main(["gutenberg", "--query", "x"])
        parse_args.assert_called_once_with(["--query", "x"])
        run.assert_called_once_with("PARSED")

    def test_config_path_command(self):
        import io
        from contextlib import redirect_stdout

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = awb.main(["config", "path"])
        self.assertEqual(code, 0)
        self.assertTrue(buffer.getvalue().strip().endswith("config.toml"))


class QueueRunnerTests(unittest.TestCase):
    def test_add_many_dedupes_and_saves_once(self):
        from booklib import queue as queue_module

        with tempfile.TemporaryDirectory() as d:
            q = queue_module.ImportQueue(Path(d) / "q.json")
            with patch.object(q, "save", wraps=q.save) as save:
                added = q.add_many([
                    ("gutenberg", "1", "G", "B1"),
                    ("gutenberg", "1", "G", "B1"),
                    ("pdf", "a.pdf", "G", "B2"),
                ])
            self.assertEqual(len(added), 3)
            self.assertEqual(save.call_count, 1)
            self.assertEqual(len(q.by_status(queue_module.PENDING)), 2)
            self.assertEqual(q.remove([added[0]["id"]]), 1)
            self.assertEqual(q.retry_failed([added[1]["id"]]), 0)

    def test_process_item_writes_book_and_marks_saved(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d) / "library"
            repo.mkdir()
            original_repo = gs.conv.DATA_REPO_DIR
            gs.conv.DATA_REPO_DIR = repo
            saved = []
            try:
                info = {"id": "158", "title": "Emma", "authors": [{"name": "Austen, Jane"}]}
                with patch.object(gs, "catalog_lookup_by_id", return_value=info), \
                        patch.object(gs, "download_text_trying_candidates", return_value="some book text " * 50), \
                        patch.object(gs, "mark_saved", side_effect=saved.append):
                    path = queue_runner.process_item({"id": "abc", "source": "158", "group": None, "base": None})
            finally:
                gs.conv.DATA_REPO_DIR = original_repo

            self.assertTrue(path.exists())
            self.assertEqual(path.parent.name, "Emma")
            self.assertEqual(saved, ["158"])
            self.assertEqual(gs.conv.read_book_metadata(path)["gutenberg_id"], "158")

    def test_process_pdf_item(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d) / "library"
            repo.mkdir()
            pdf = Path(d) / "My Book.pdf"
            pdf.write_bytes(b"%PDF-fake")
            original_repo = gs.conv.DATA_REPO_DIR
            gs.conv.DATA_REPO_DIR = repo
            try:
                with patch("pdfcon.pdf_to_text", return_value="chapter text " * 30), \
                        patch("booklib.pdfmeta.read_pdf_metadata", return_value={}):
                    path = queue_runner.process_item({"id": "x", "kind": "pdf", "source": str(pdf), "group": None, "base": None})
            finally:
                gs.conv.DATA_REPO_DIR = original_repo
            self.assertTrue(path.exists())
            self.assertEqual(gs.conv.read_book_metadata(path)["source"], "pdf")

    def test_process_file_item(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d) / "library"
            repo.mkdir()
            source = Path(d) / "notes.md"
            source.write_text("# Title\n\nbody text\n", encoding="utf-8")
            original_repo = gs.conv.DATA_REPO_DIR
            gs.conv.DATA_REPO_DIR = repo
            try:
                path = queue_runner.process_item({"id": "x", "kind": "file", "source": str(source), "group": None, "base": None})
            finally:
                gs.conv.DATA_REPO_DIR = original_repo
            self.assertTrue(path.exists())
            self.assertEqual(gs.conv.read_book_metadata(path)["source"], "file")

    def test_run_pending_stops_after_current_item_when_cancelled(self):
        import threading

        with tempfile.TemporaryDirectory() as d:
            original = config.STATE_DIR
            config.STATE_DIR = Path(d)
            try:
                q = queue.ImportQueue()
                first = q.add("gutenberg", "1")
                second = q.add("gutenberg", "2")
                cancel = threading.Event()

                def fake_process(item, *args):
                    cancel.set()
                    return Path("done.txt")

                with patch.object(queue_runner, "process_item", side_effect=fake_process):
                    results = queue_runner.run_pending(cancel_event=cancel)
                reloaded = queue.ImportQueue()
            finally:
                config.STATE_DIR = original

            self.assertEqual(len(results), 1)
            self.assertEqual(reloaded.get(first["id"])["status"], queue.DONE)
            self.assertEqual(reloaded.get(second["id"])["status"], queue.PENDING)

    def test_run_pending_records_failure(self):
        with tempfile.TemporaryDirectory() as d:
            original = config.STATE_DIR
            config.STATE_DIR = Path(d)
            try:
                q = queue.ImportQueue()
                q.add("gutenberg", "999")
                with patch.object(queue_runner, "process_item", side_effect=RuntimeError("boom")):
                    results = queue_runner.run_pending()
                reloaded = queue.ImportQueue()
            finally:
                config.STATE_DIR = original

            self.assertEqual(results[0][2], "boom")
            self.assertEqual(reloaded.items[0]["status"], queue.FAILED)


class DownloadCacheTests(unittest.TestCase):
    def test_second_download_uses_cache(self):
        from booklib import cache

        with tempfile.TemporaryDirectory() as d:
            raw_cache = cache.RawTextCache(Path(d))
            body = b"A book line that is long enough. " * 20
            with patch.object(gs, "_get_with_retries", return_value=body) as fetch, \
                    patch.object(gs.cache, "get_raw_cache", return_value=raw_cache):
                first = gs.download_text("https://host/cache/epub/158/pg158.txt")
                second = gs.download_text("https://host/cache/epub/158/pg158.txt")
            self.assertEqual(first, second)
            self.assertEqual(fetch.call_count, 1)

    def test_cache_can_be_bypassed(self):
        from booklib import cache

        with tempfile.TemporaryDirectory() as d:
            raw_cache = cache.RawTextCache(Path(d))
            body = b"A book line that is long enough. " * 20
            with patch.object(gs, "_get_with_retries", return_value=body) as fetch, \
                    patch.object(gs.cache, "get_raw_cache", return_value=raw_cache):
                gs.download_text("https://host/cache/epub/158/pg158.txt", use_cache=False)
                gs.download_text("https://host/cache/epub/158/pg158.txt", use_cache=False)
            self.assertEqual(fetch.call_count, 2)

    def test_gutenberg_id_from_url(self):
        self.assertEqual(gs.gutenberg_id_from_url("https://h/cache/epub/158/pg158.txt"), "158")
        self.assertEqual(gs.gutenberg_id_from_url("https://h/files/42/42-0.txt"), "42")
        self.assertIsNone(gs.gutenberg_id_from_url("https://h/index.json"))

    def test_get_rejects_non_http_schemes(self):
        with self.assertRaises(ValueError):
            gs._get("file:///etc/passwd", timeout=1)


class ParallelTests(unittest.TestCase):
    def test_map_ordered_preserves_input_order(self):
        from booklib import parallel

        self.assertEqual(parallel.map_ordered(str, [3, 1, 2], workers=2), ["3", "1", "2"])
        self.assertEqual(parallel.map_ordered(str, [], workers=2), [])

    def test_extract_many_sequential(self):
        from booklib import parallel

        with patch("pdfcon.pdf_to_text", return_value="TEXT"):
            result = parallel.extract_many([Path("a.pdf"), Path("b.pdf")], workers=1)
        self.assertEqual(result, {Path("a.pdf"): "TEXT", Path("b.pdf"): "TEXT"})


if __name__ == "__main__":
    unittest.main()
