"""Pilot tests for the restructured Textual TUI (no network, no real library)."""
import logging
import sys
import unittest
from pathlib import Path

# unittest's async runner enables asyncio debug mode, which logs every slow
# callback. The TUI tests are intentionally chatty; keep the output readable.
logging.getLogger("asyncio").setLevel(logging.WARNING)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from textual.widgets import Button, DataTable, Input, ProgressBar, Select, Static, TabbedContent  # noqa: E402

from booklib.tui.app import BookApp  # noqa: E402
from booklib.tui.services import TuiServices  # noqa: E402


class TuiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.calls = []
        self.queued = [{
            "id": "q1", "status": "pending", "kind": "gutenberg", "source": "158",
            "group": "Classics", "base": "Emma", "attempts": 0, "error": None,
        }]
        self.submissions = [{
            "path": "/tmp/bundle-158", "gutenberg_id": "158", "sha256": "abc123",
            "valid": True, "problems": [],
        }]
        self.dup_index = {"local": {"by_gid": {}, "by_rel": {}, "titles": []}, "origin": {"by_gid": {}, "by_rel": {}, "titles": []}, "origin_sha": "abc1234"}
        self.library = [{
            "path": "/library/Classics/Emma V1P.txt", "group": "Classics",
            "name": "Emma V1P.txt", "title": "Emma", "author": "Austen, Jane",
        }]
        self.services = TuiServices(
            list_pdfs=lambda: [Path("Alpha.pdf"), Path("Beta.pdf")],
            list_import_files=lambda: [Path("Notes.md")],
            search_books=self._search,
            enqueue=self._enqueue,
            enqueue_many=self._enqueue_many,
            list_queue=lambda: list(self.queued),
            run_queue=self._run_queue,
            retry_failed=self._retry_failed,
            remove_queue=self._remove_queue,
            clear_done=self._clear_done,
            rebuild_index=self._rebuild_index,
            list_submissions=lambda: list(self.submissions),
            validate_submission=lambda path: self.calls.append(("validate", str(path))) or [],
            prepare_submission=self._prepare,
            open_submission_pr=lambda path: self.calls.append(("open-pr", str(path))) or "https://example.invalid/pr/1",
            repo_status=lambda: {"branch": "staging", "dirty": False, "changed": [], "count": 0},
            list_library=lambda query="": list(self.library),
            delete_books=lambda paths: self.calls.append(("delete", [str(p) for p in paths])) or len(paths),
            rename_group=lambda old, new: self.calls.append(("rename", old, new)) or new,
            renumber_group=lambda group: self.calls.append(("renumber", group)) or 1,
            health_check=lambda: ["[ok] python: 3.12"],
            cache_stats=lambda: "cache: 1 book",
            publish_submissions=lambda paths: self.calls.append(("publish", [str(p) for p in paths])) or [Path("Emma V1P.txt")],
            commit_paths=lambda paths, message, push=False: self.calls.append(("commit", list(paths), push)) or {"committed": True, "pushed": True, "branch": "staging"},
            promote_staging=lambda: self.calls.append(("promote",)) or {"merged": "origin/staging -> main", "pushed": True},
            duplicate_index=lambda: dict(self.dup_index),
            restore_backups=lambda: self.calls.append(("restore-backups",)) or ["a.txt", "b.txt"],
            restore_from_git=lambda: self.calls.append(("restore-git",)) or {"before": {"count": 2}, "after": {"count": 0}},
            fetch_origin=lambda: self.calls.append(("fetch-origin",)),
        )

    def _search(self, source, query, language=None):
        self.calls.append(("search", source, query, language))
        return [{"id": "158", "title": "Emma", "authors": [{"name": "Austen, Jane"}], "already_saved": False}]

    def _enqueue(self, kind, source, group, base):
        self.calls.append(("enqueue", kind, source, group, base))
        item = {"id": f"q{len(self.queued) + 1}", "status": "pending", "kind": kind, "source": source, "group": group, "base": base, "attempts": 0, "error": None}
        self.queued.append(item)
        return item

    def _enqueue_many(self, entries):
        self.calls.append(("enqueue-many", [dict(e) for e in entries]))
        return [self._enqueue(e["kind"], e["source"], e["group"], e["base"]) for e in entries]

    def _prepare(self, gid, raw_file=None, note=""):
        self.calls.append(("prepare", str(gid)))
        return Path(f"/tmp/bundle-{gid}")

    def _run_queue(self, ids=None, progress=None, event=None, cancel_event=None):
        self.calls.append(("run", list(ids) if ids else None))
        result = ({"id": "q1", "kind": "gutenberg", "source": "158"}, Path("Emma V1P.txt"), None)
        if event:
            event({"id": "q1", "kind": "gutenberg", "source": "158", "stage": "cleaning", "current": 1, "total": 1, "message": "Cleaning text"})
            event({"id": "q1", "kind": "gutenberg", "source": "158", "stage": "done", "current": 1, "total": 1, "message": "Emma V1P.txt"})
        if progress:
            progress(result)
        return [result]

    def _retry_failed(self, ids=None):
        self.calls.append(("retry", list(ids) if ids else None))
        return 1

    def _remove_queue(self, ids):
        self.calls.append(("remove", list(ids)))
        return len(ids)

    def _clear_done(self):
        self.calls.append(("clear",))
        return 2

    def _rebuild_index(self):
        self.calls.append(("rebuild",))
        return 3

    async def _wait_for(self, app, pilot, predicate, attempts=60) -> None:
        for _ in range(attempts):
            if predicate():
                return
            await pilot.pause()
        await pilot.pause()

    async def _wait_and_click(self, app, pilot, selector: str) -> None:
        """Click a modal button once it actually exists/is laid out (slow Windows CI)."""
        for _ in range(60):
            try:
                widget = app.query_one(selector)
            except Exception:
                await pilot.pause()
                continue
            if widget.display and widget.region.width > 0:
                break
            await pilot.pause()
        await pilot.click(selector)

    async def test_boot_contributor_dashboard_and_tables(self):
        app = BookApp(services=self.services)
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            self.assertEqual(app.query_one("#source-table", DataTable).row_count, 2)
            self.assertEqual(app.query_one("#queue-table", DataTable).row_count, 1)
            self.assertEqual(app.query_one("#library-table", DataTable).row_count, 0)
            app.query_one(TabbedContent).active = "tab-submissions"
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertEqual(app.query_one("#submission-table", DataTable).row_count, 1)
            app.query_one(TabbedContent).active = "tab-library"
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertEqual(app.query_one("#library-table", DataTable).row_count, 1)
            self.assertFalse(app.query_one("#maintainer-actions").display)
            self.assertIn("contributor", str(app.query_one("#dashboard", Static).render()))

    async def test_space_toggles_and_select_all(self):
        app = BookApp(services=self.services, role="maintainer")
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            app.query_one(TabbedContent).active = "tab-add"
            await pilot.pause()
            table = app.query_one("#source-table", DataTable)
            table.focus()
            await pilot.press("space")
            await pilot.pause()
            self.assertEqual(len(app._selection), 1)
            await pilot.click("#add-selected")
            await pilot.pause()
            enqueue_calls = [c for c in self.calls if c[0] == "enqueue-many"]
            self.assertEqual(len(enqueue_calls[0][1]), 1)

    async def test_select_all_button_queues_multiple_pdfs(self):
        app = BookApp(services=self.services, role="maintainer")
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            app.query_one(TabbedContent).active = "tab-add"
            await pilot.pause()
            await pilot.click("#select-all")
            await pilot.click("#add-selected")
            await pilot.pause()
            entries = [c for c in self.calls if c[0] == "enqueue-many"][0][1]
            self.assertEqual(len(entries), 2)
            self.assertEqual({e["base"] for e in entries}, {"Alpha", "Beta"})

    async def test_contributor_pdf_selection_is_rejected_for_submission(self):
        app = BookApp(services=self.services)
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            app.query_one(TabbedContent).active = "tab-add"
            await pilot.pause()
            await pilot.click("#select-all")
            await pilot.click("#add-selected")
            await pilot.pause()
            self.assertFalse([c for c in self.calls if c[0] == "prepare"])
            self.assertIn("Gutenberg", str(app.query_one("#source-status", Static).render()))

    async def test_gutenberg_search_and_prepare_submission(self):
        app = BookApp(services=self.services)
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            app.query_one(TabbedContent).active = "tab-add"
            await pilot.pause()
            app.query_one("#source-kind", Select).value = "gutenberg"
            await pilot.pause()
            app.query_one("#query", Input).value = "emma"
            await pilot.click("#search")
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertEqual(app.query_one("#source-table", DataTable).row_count, 1)
            await pilot.click("#select-all")
            await pilot.click("#add-selected")
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertIn(("prepare", "158"), self.calls)

    async def test_process_selected_queue_item(self):
        app = BookApp(services=self.services)
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            app.query_one(TabbedContent).active = "tab-queue"
            await pilot.pause()
            table = app.query_one("#queue-table", DataTable)
            table.focus()
            await pilot.press("space")
            await pilot.click("#run-queue")
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertIn(("run", ["q1"]), self.calls)
            self.assertIn("Local only", str(app.query_one("#queue-status", Static).render()))
            self.assertIn("done", str(app.query_one("#queue-current", Static).render()))
            self.assertIn("cleaning", "\\n".join(str(line) for line in app.query_one("#queue-log").lines))
            self.assertEqual(app.query_one("#queue-progress", ProgressBar).progress, 1)

    async def test_toggle_preserves_cursor_position(self):
        app = BookApp(services=self.services, role="maintainer")
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            app.query_one(TabbedContent).active = "tab-add"
            await pilot.pause()
            table = app.query_one("#source-table", DataTable)
            table.focus()
            await pilot.press("down")
            await pilot.pause()
            before = table.cursor_row
            await pilot.press("space")
            await pilot.pause()
            self.assertEqual(table.cursor_row, before)
            self.assertEqual(len(app._selection), 1)

    async def test_control_hints_are_visible(self):
        app = BookApp(services=self.services)
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            text = " ".join(str(w.render()) for w in app.query(".controls"))
            self.assertIn("Space", text)
            self.assertIn("select all", text.lower())

    async def test_publish_plan_shows_selected_bundle(self):
        app = BookApp(services=self.services, role="maintainer")
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            app.query_one(TabbedContent).active = "tab-submissions"
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
            app._submission_selection.add("/tmp/bundle-158")
            app._update_publish_plan()
            await pilot.pause()
            plan = str(app.query_one("#publish-plan", Static).render())
            self.assertIn("158", plan)
            self.assertIn("Publish", plan)
            self.assertIn("index.json", plan)

    async def test_add_books_marks_origin_duplicate_and_contributor_is_blocked(self):
        self.dup_index = {
            "origin_sha": "deadbee",
            "local": {"by_gid": {}, "by_rel": {}, "titles": []},
            "origin": {"by_gid": {"158": "Classics/Emma V1P.txt"}, "by_rel": {}, "titles": []},
        }
        app = BookApp(services=self.services)
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            app.query_one(TabbedContent).active = "tab-add"
            await pilot.pause()
            app.query_one("#source-kind", Select).value = "gutenberg"
            await pilot.pause()
            app.query_one("#query", Input).value = "emma"
            await pilot.click("#search")
            await app.workers.wait_for_complete()
            await self._wait_for(app, pilot, lambda: bool(app._source_rows))
            self.assertEqual(app._source_rows[0]["dup_status"], "on origin")
            await pilot.click("#select-all")
            await pilot.click("#add-selected")
            await pilot.pause()
            self.assertFalse([c for c in self.calls if c[0] == "prepare"])
            self.assertIn("Already in the library", str(app.query_one("#source-status", Static).render()))

    async def test_maintainer_duplicate_queue_requires_confirmation(self):
        self.dup_index = {
            "origin_sha": "deadbee",
            "local": {"by_gid": {}, "by_rel": {}, "titles": []},
            "origin": {"by_gid": {"158": "Classics/Emma V1P.txt"}, "by_rel": {}, "titles": []},
        }
        app = BookApp(services=self.services, role="maintainer")
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            app.query_one(TabbedContent).active = "tab-add"
            await pilot.pause()
            app.query_one("#source-kind", Select).value = "gutenberg"
            await pilot.pause()
            app.query_one("#query", Input).value = "emma"
            await pilot.click("#search")
            await app.workers.wait_for_complete()
            await self._wait_for(app, pilot, lambda: bool(app._source_rows))
            await pilot.click("#select-all")
            await pilot.click("#add-selected")
            await pilot.pause()
            await self._wait_and_click(app, pilot, "#confirm-no")
            await pilot.pause()
            self.assertFalse([c for c in self.calls if c[0] == "enqueue-many"])

    async def test_contributor_cannot_publish(self):
        app = BookApp(services=self.services)
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            app._submission_selection.add("/tmp/bundle-158")
            app.publish_selected()
            await pilot.pause()
            self.assertFalse([c for c in self.calls if c[0] == "publish"])
            self.assertIn("Denied", str(app.query_one("#submission-status", Static).render()))

    async def test_maintainer_publish_requires_confirmation(self):
        app = BookApp(services=self.services, role="maintainer")
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            app._submission_selection.add("/tmp/bundle-158")
            app.query_one(TabbedContent).active = "tab-submissions"
            await pilot.pause()
            await pilot.click("#publish-selected")
            await pilot.pause()
            await self._wait_and_click(app, pilot, "#confirm-yes")
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertTrue([c for c in self.calls if c[0] == "publish"])

    async def test_maintainer_publish_cancel_does_nothing(self):
        app = BookApp(services=self.services, role="maintainer")
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            app._submission_selection.add("/tmp/bundle-158")
            app.query_one(TabbedContent).active = "tab-submissions"
            await pilot.pause()
            await pilot.click("#publish-selected")
            await pilot.pause()
            await self._wait_and_click(app, pilot, "#confirm-no")
            await pilot.pause()
            self.assertFalse([c for c in self.calls if c[0] == "publish"])

    async def test_role_switch_to_maintainer_asks_confirmation(self):
        app = BookApp(services=self.services)
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            app.query_one("#role-select", Select).value = "maintainer"
            await pilot.pause()
            await self._wait_and_click(app, pilot, "#confirm-yes")
            await pilot.pause()
            self.assertEqual(app.role, "maintainer")
            self.assertTrue(app.query_one("#maintainer-actions").display)

    async def test_retry_remove_clear_and_rebuild(self):
        app = BookApp(services=self.services)
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            app._queue_selection.add("q1")
            app.query_one(TabbedContent).active = "tab-queue"
            await pilot.pause()
            await pilot.click("#retry-selected")
            await app.workers.wait_for_complete()
            app.query_one(TabbedContent).active = "tab-library"
            await pilot.pause()
            app.query_one("#library-rebuild", Button).press()
            await pilot.pause()
            self.assertIn(("retry", ["q1"]), self.calls)
            self.assertIn(("rebuild",), self.calls)

    async def test_library_delete_requires_confirmation(self):
        app = BookApp(services=self.services, role="maintainer")
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            app._library_selection.add("/library/Classics/Emma V1P.txt")
            app.query_one(TabbedContent).active = "tab-library"
            await pilot.pause()
            await pilot.click("#delete-books")
            await pilot.pause()
            await self._wait_and_click(app, pilot, "#confirm-no")
            await pilot.pause()
            self.assertFalse([c for c in self.calls if c[0] == "delete"])

    async def test_restore_backups_maintainer(self):
        app = BookApp(services=self.services, role="maintainer")
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            app.query_one(TabbedContent).active = "tab-library"
            await pilot.pause()
            await pilot.click("#restore-backups")
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertIn(("restore-backups",), self.calls)
            self.assertIn("Restored 2", str(app.query_one("#library-status", Static).render()))

    async def test_restore_backups_contributor_denied(self):
        app = BookApp(services=self.services)
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            app.query_one(TabbedContent).active = "tab-library"
            await pilot.pause()
            await pilot.click("#restore-backups")
            await pilot.pause()
            self.assertFalse([c for c in self.calls if c[0] == "restore-backups"])
            self.assertIn("Denied", str(app.query_one("#library-status", Static).render()))

    async def test_restore_tracked_requires_confirmation(self):
        app = BookApp(services=self.services, role="maintainer")
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            app.query_one(TabbedContent).active = "tab-library"
            await pilot.pause()
            await pilot.click("#restore-git")
            await pilot.pause()
            await self._wait_and_click(app, pilot, "#confirm-no")
            await pilot.pause()
            self.assertFalse([c for c in self.calls if c[0] == "restore-git"])
            await pilot.click("#restore-git")
            await pilot.pause()
            await self._wait_and_click(app, pilot, "#confirm-yes")
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertIn(("restore-git",), self.calls)

    def test_derive_pending_paths_includes_untracked_book_folders(self):
        app = BookApp(services=self.services, role="maintainer")
        app._repo_status = {"changed": [" M index.json", "?? The spoiled Buddha/", "?? .github/evil.txt", "?? tools/x.py"]}
        derived = app._derive_pending_commit_paths()
        self.assertIn("index.json", derived)
        self.assertIn("The spoiled Buddha/", derived)
        self.assertFalse(any(".github" in path or "tools" in path for path in derived))

    async def test_health_and_cache_tools(self):
        app = BookApp(services=self.services)
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            await pilot.click("#health")
            await pilot.click("#cache-stats")
            await app.workers.wait_for_complete()
            await pilot.pause()
            log = app.query_one("#home-log")
            self.assertIn("python", "\n".join(str(line) for line in log.lines))
    async def test_layout_harness_80x24(self):
        from scripts.verify_tui import verify_case

        for role in ("contributor", "maintainer"):
            issues = await verify_case((80, 24), role, None)
            self.assertEqual([], issues, f"{role}: {issues}")


if __name__ == "__main__":
    unittest.main()
