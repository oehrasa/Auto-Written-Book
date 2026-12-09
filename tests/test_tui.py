"""Pilot tests for the Textual TUI (no network, no real library)."""
import logging
import sys
import unittest
from pathlib import Path

# unittest's async runner enables asyncio debug mode, which logs every slow
# callback. The TUI tests are intentionally chatty; keep the output readable.
logging.getLogger("asyncio").setLevel(logging.WARNING)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from textual.widgets import Button, DataTable, Input, TabbedContent  # noqa: E402

from booklib.tui.app import BookApp  # noqa: E402
from booklib.tui.services import TuiServices  # noqa: E402


class TuiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.calls = []
        self.queued = []
        self.services = TuiServices(
            list_pdfs=lambda: [Path("Alpha.pdf"), Path("Beta.pdf")],
            search_books=self._search,
            enqueue=self._enqueue,
            list_queue=lambda: list(self.queued),
            run_queue=self._run_queue,
            retry_failed=self._retry_failed,
            clear_done=self._clear_done,
            rebuild_index=self._rebuild_index,
        )

    def _retry_failed(self):
        self.calls.append(("retry",))
        return 1

    def _clear_done(self):
        self.calls.append(("clear",))
        return 2

    def _rebuild_index(self):
        self.calls.append(("rebuild",))
        return 3

    def _search(self, source, query):
        self.calls.append(("search", source, query))
        return [{"id": "158", "title": "Emma", "authors": [{"name": "Austen, Jane"}]}]

    def _enqueue(self, kind, source, group, base):
        self.calls.append(("enqueue", kind, source, group, base))
        item = {
            "id": f"id{len(self.queued) + 1}", "status": "pending", "kind": kind,
            "source": source, "group": group, "base": base,
        }
        self.queued.append(item)
        return item

    def _run_queue(self):
        self.calls.append(("run",))
        return [("item", None, None)]

    async def test_import_tab_lists_pdfs(self):
        app = BookApp(services=self.services)
        async with app.run_test() as pilot:
            await pilot.pause()
            table = app.query_one("#pdf-table", DataTable)
            self.assertEqual(table.row_count, 2)

    async def test_search_button_populates_table(self):
        app = BookApp(services=self.services)
        async with app.run_test() as pilot:
            app.query_one(TabbedContent).active = "tab-search"
            await pilot.pause()
            app.query_one("#query", Input).value = "emma"
            await pilot.click("#search")
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertEqual(app.query_one("#search-table", DataTable).row_count, 1)
            self.assertIn(("search", "catalog", "emma"), self.calls)

    async def test_add_pdf_to_queue(self):
        app = BookApp(services=self.services)
        async with app.run_test() as pilot:
            await pilot.pause()
            app.query_one("#pdf-base", Input).value = "AlphaBase"
            await pilot.click("#add-pdf")
            await pilot.pause()
            self.assertIn(("enqueue", "pdf", str(Path("Alpha.pdf")), "Alpha", "AlphaBase"), self.calls)
            self.assertEqual(app.query_one("#queue-table", DataTable).row_count, 1)

    async def test_run_queue_action(self):
        app = BookApp(services=self.services)
        async with app.run_test() as pilot:
            await pilot.pause()
            app.action_run_queue()
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertIn(("run",), self.calls)

    async def test_rebuild_index_button(self):
        app = BookApp(services=self.services)
        async with app.run_test() as pilot:
            await pilot.pause()
            app.query_one("#rebuild", Button).press()
            await pilot.pause()
            self.assertIn(("rebuild",), self.calls)

    async def test_retry_and_clear_buttons(self):
        app = BookApp(services=self.services)
        async with app.run_test() as pilot:
            await pilot.pause()
            app.query_one("#retry", Button).press()
            app.query_one("#clear", Button).press()
            await pilot.pause()
            self.assertIn(("retry",), self.calls)
            self.assertIn(("clear",), self.calls)


if __name__ == "__main__":
    unittest.main()
