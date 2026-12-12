"""Textual app: Home / Add books / Processing / Submissions / Library.

The layout follows the real pipeline instead of hiding it behind vague words:

    select → queue → process locally (download/extract + clean)
           → rebuild index → commit/push staging → promote main (Pages)

Role is a UI preference, not authorization. Contributor mode never calls
maintainer-only services; maintainer mode still requires confirmation for
publish/commit/promote/delete and the operator's real git/GitHub permissions.
"""
import inspect
from pathlib import Path
import threading
import time

from textual import work
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Log,
    ProgressBar,
    Select,
    Static,
    TabbedContent,
    TabPane,
)

from .services import TuiServices, default_services

ROLE_CONTRIBUTOR = "contributor"
ROLE_MAINTAINER = "maintainer"
ROLES = (ROLE_CONTRIBUTOR, ROLE_MAINTAINER)

HELP_TEXT = """Workflow stages

1. Add books — select PDFs, Gutenberg results or import files (Space toggles).
2. Processing queue — downloads/extracts and cleans locally only.
   This does NOT rebuild index.json, commit, push, open a PR, or publish.
3. Index — rebuild index.json from the local library files/sidecars.
4. Commit staging — maintainer-only; records cleaned files on staging.
5. Promote — merges staging into main; GitHub Pages then serves it in-game.

Contributors submit raw text by PR to staging and never publish directly.
Maintainer mode is a UI convenience, not a permission: GitHub/git credentials
and confirmations still apply.
"""


class ConfirmModal(ModalScreen[bool]):
    """Small confirmation dialog returning True/False."""

    def __init__(self, message: str, confirm_label: str = "Confirm"):
        super().__init__()
        self.message_text = message
        self.confirm_label = confirm_label

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm-dialog"):
            yield Static(self.message_text)
            with Horizontal(classes="buttons"):
                yield Button(self.confirm_label, id="confirm-yes", variant="error")
                yield Button("Cancel", id="confirm-no")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "confirm-yes")


def _call_adapt(func, *args, **kwargs):
    """Call a service function, dropping optional kwargs it doesn't accept."""
    try:
        parameters = inspect.signature(func).parameters
    except (TypeError, ValueError):
        return func(*args, **kwargs)
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in parameters.values()):
        return func(*args, **kwargs)
    accepted = {k: v for k, v in kwargs.items() if k in parameters}
    positional = [
        p for p in parameters.values()
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    return func(*args[: len(positional)], **accepted)


class BookApp(App):
    CSS_PATH = "app.tcss"
    TITLE = "Auto-Written-Book"
    HORIZONTAL_BREAKPOINTS = [(0, "-narrow"), (100, "-wide")]
    VERTICAL_BREAKPOINTS = [(0, "-short"), (30, "-tall")]
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("ctrl+r", "run_queue", "Process selected"),
        ("question_mark", "help", "Help"),
        ("space", "toggle_selection", "Toggle selection"),
        ("a", "select_all", "Select all"),
        ("x", "clear_selection", "Clear selection"),
    ]

    def __init__(self, services: TuiServices | None = None, role: str = ROLE_CONTRIBUTOR):
        super().__init__()
        self.role = role if role in ROLES else ROLE_CONTRIBUTOR
        self._owns_services = services is None
        self.services = services or default_services(self.role)

        self._pdfs: list[Path] = []
        self._files: list[Path] = []
        self._search_results: list[dict] = []
        self._source_kind = "pdf"
        self._source_rows: list[dict] = []
        self._selection: set[str] = set()

        self._queue_items: list[dict] = []
        self._queue_selection: set[str] = set()

        self._submission_rows: list[dict] = []
        self._submission_selection: set[str] = set()

        self._library_rows: list[dict] = []
        self._library_selection: set[str] = set()

        self._repo_status: dict = {}
        self._pending_commit_paths: list[str] = []
        self._status_overrides: dict[str, str] = {}
        self._queue_started_at: float | None = None
        self._queue_last_event_at: float | None = None
        self._queue_total: int = 0
        self._queue_completed: set[str] = set()
        self._queue_last_stage: str = ""
        self._queue_cancel_event = None
        self._queue_timer = None
        self._setting_role = False
        self._refresh_token = 0
        self._refresh_tokens: dict[str, int] = {}
        self._loaded_sections: set[str] = set()
        self._dup_index: dict | None = None
        self._suggest_cache: dict[tuple[str, str], str] = {}
        self._group_cache: dict[str, str] = {}
        self._widget_cache: dict[str, object] = {}

    # --- layout -------------------------------------------------------------
    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(classes="topbar"):
            yield Static("Role (UI only — GitHub permissions still apply):", classes="topbar-label")
            yield Select(
                [(ROLE_CONTRIBUTOR.title(), ROLE_CONTRIBUTOR), (ROLE_MAINTAINER.title(), ROLE_MAINTAINER)],
                value=self.role,
                allow_blank=False,
                id="role-select",
            )
            yield Static("", id="repo-summary")

        with TabbedContent(initial="tab-home"):
            with TabPane("Home", id="tab-home"):
                yield Static("Loading…", id="dashboard")
                with Horizontal(classes="buttons"):
                    yield Button("Add books", id="go-add", variant="primary")
                    yield Button("Processing", id="go-queue")
                    yield Button("Submissions / PR", id="go-submissions")
                    yield Button("Library", id="go-library")
                with Horizontal(classes="buttons"):
                    yield Button("Health check", id="health")
                    yield Button("Cache stats", id="cache-stats")
                yield Log(id="home-log")

            with TabPane("Add books", id="tab-add"):
                yield Select(
                    [("PDF folder", "pdf"), ("Gutenberg", "gutenberg"), ("Import file (EPUB/MD/TXT)", "file")],
                    value="pdf",
                    allow_blank=False,
                    id="source-kind",
                )
                with Horizontal(classes="query-row"):
                    yield Input(placeholder="Search Gutenberg title/author, then press Search", id="query")
                    yield Select(
                        [("Catalog (offline)", "catalog"), ("Gutendex", "gutendex")],
                        value="catalog",
                        allow_blank=False,
                        id="search-backend",
                    )
                    yield Button("Search", id="search", variant="primary")
                    yield Button("Refresh", id="refresh-sources")
                with Horizontal(classes="main-split"):
                    with Vertical(classes="main-column"):
                        yield DataTable(id="source-table")
                        with Horizontal(classes="buttons"):
                            yield Button("Select all", id="select-all")
                            yield Button("Clear", id="clear-selection")
                            yield Button("Queue selected", id="add-selected", variant="primary")
                        yield Static("", id="source-status")
                        yield Static(
                            "Controls: Space toggle • A select all • X clear • Enter toggle • Tab move focus • ? help",
                            classes="controls",
                        )
                    with Vertical(classes="inspector-column"):
                        yield Static("Inspector", classes="inspector-title")
                        yield Static("Select a row to see details.", id="inspector")
                        yield Input(placeholder="Group override (blank = suggested per book)", id="bulk-group")
                        yield Input(placeholder="Base override (single selection only)", id="bulk-base")
                        yield Static(
                            "Space toggles selection. Processing is local only — it does not commit, push or publish.",
                            id="add-help",
                        )

            with TabPane("Processing", id="tab-queue"):
                yield Static(
                    "Processing downloads/extracts and cleans into the local library only. "
                    "It does not rebuild index.json, commit, push, open a PR, or promote to main.",
                    classes="explain",
                )
                yield DataTable(id="queue-table")
                with Horizontal(classes="buttons"):
                    yield Button("Process locally", id="run-queue", variant="primary")
                    yield Button("Retry failed", id="retry-selected")
                    yield Button("Remove", id="remove-selected")
                    yield Button("Clear done", id="clear-done")
                yield Static("", id="queue-status")
                with Horizontal(classes="queue-progress-row"):
                    yield ProgressBar(id="queue-progress", total=1, show_eta=False)
                    yield Static("Not processing", id="queue-current")
                    yield Button("Stop", id="cancel-queue")
                yield Static(
                    "Controls: Space select jobs • A select all • X clear • Ctrl+R process selected",
                    classes="controls",
                )
                yield Log(id="queue-log")

            with TabPane("Submissions", id="tab-submissions"):
                yield Static(
                    "Contributors: prepare a raw bundle and open a PR to staging. "
                    "Maintainers: publish (verify + clean), rebuild index, commit staging, then promote to main.",
                    classes="explain",
                )
                yield DataTable(id="submission-table")
                with Horizontal(classes="buttons", id="contributor-actions"):
                    yield Input(placeholder="Gutenberg ID(s), comma-separated", id="submission-ids")
                    yield Button("Prepare", id="prepare-submission", variant="primary")
                    yield Button("Validate", id="validate-submission")
                    yield Button("Open PR", id="open-pr")
                with Horizontal(classes="buttons", id="maintainer-actions"):
                    yield Button("Publish selected", id="publish-selected", variant="warning")
                    yield Button("Rebuild index", id="rebuild")
                    yield Button("Commit staging", id="commit-staging")
                    yield Button("Promote to main", id="promote-main", variant="error")
                yield Static("", id="submission-status")
                yield Static("Publish plan will appear here after selecting a bundle.", id="publish-plan")
                yield Log(id="submission-log")

            with TabPane("Library", id="tab-library"):
                with Horizontal(classes="query-row"):
                    yield Input(placeholder="Search library title/author/file", id="library-query")
                    yield Button("Search", id="library-search", variant="primary")
                    yield Button("Rebuild index", id="library-rebuild")
                yield DataTable(id="library-table")
                with Horizontal(classes="buttons"):
                    yield Input(placeholder="New group name (for rename)", id="rename-group-input")
                    yield Button("Rename group", id="rename-group")
                    yield Button("Renumber", id="renumber-group")
                    yield Button("Delete", id="delete-books", variant="error")
                    yield Button("Restore backups", id="restore-backups")
                    yield Button("Restore tracked", id="restore-git")
                yield Static("", id="library-status")
                yield Static(
                    "Controls: Space select • A select all • X clear",
                    classes="controls",
                )
        yield Footer()

    def on_mount(self) -> None:
        tables = {
            "#source-table": (("", "Title / file", "Author / group", "Suggested base", "Status"), (4, 36, 22, 16, 14)),
            "#queue-table": (("", "Status", "Kind / source", "Group / base", "Attempts", "Error"), (4, 12, 28, 22, 10, 24)),
            "#submission-table": (("", "Gutenberg", "Bundle folder", "SHA-256", "Valid", "Problems"), (4, 10, 28, 14, 8, 28)),
            "#library-table": (("", "Group", "File", "Title", "Author"), (4, 22, 30, 28, 20)),
        }
        for selector, (columns, widths) in tables.items():
            table = self.query_one(selector, DataTable)
            table.add_columns(*columns)
            for column, width in zip(table.ordered_columns, widths):
                column.width = width
            table.fixed_columns = 1
        self._apply_role_visibility()
        self._apply_source_control_visibility()
        self.refresh_sections({"source", "queue", "repo"})

    # --- role handling ------------------------------------------------------
    def _apply_source_control_visibility(self) -> None:
        gutenberg = self._source_kind == "gutenberg"
        for widget_id in ("query", "search-backend", "search"):
            self.query_one(f"#{widget_id}").display = gutenberg

    def _apply_role_visibility(self) -> None:
        maintainer = self.role == ROLE_MAINTAINER
        self.query_one("#maintainer-actions", Horizontal).display = maintainer
        self.query_one("#add-selected", Button).label = (
            "Queue selected" if maintainer else "Prepare submissions"
        )
        summary = self.query_one("#repo-summary", Static)
        branch = self._repo_status.get("branch", "?")
        dirty = self._repo_status.get("count", 0)
        summary.update(f"branch: {branch} • dirty files: {dirty} • mode: {self.role}")

    def _set_status(self, widget_id: str, text: str) -> None:
        widget = self._widget_cache.get(widget_id)
        if widget is None:
            widget = self.query_one(widget_id, Static)
            self._widget_cache[widget_id] = widget
        widget.update(text)

    def _set_status_next_refresh(self, widget_id: str, text: str) -> None:
        """Status that survives the asynchronous refresh triggered alongside it."""
        self._status_overrides[widget_id] = text
        self._set_status(widget_id, text)

    def confirm_action(self, message: str, label: str, callback) -> None:
        """Show a confirmation modal; ``callback(bool)`` runs on dismissal."""
        self.push_screen(ConfirmModal(message, label), callback=callback)

    def _maintainer_fn(self, name: str, status_widget: str = "#submission-status"):
        if self.role != ROLE_MAINTAINER:
            self._set_status(status_widget, "Denied: switch to Maintainer mode for this action (GitHub permissions still apply).")
            return None
        fn = getattr(self.services, name, None)
        if fn is None:
            self._set_status(status_widget, "Denied: maintainer service is unavailable in this TUI configuration.")
            return None
        return fn

    # --- suggestions ---------------------------------------------------------
    def _suggest(self, title: str, author: str = "") -> str:
        key = (title, author)
        if key not in self._suggest_cache:
            from ..naming import suggest_base_name

            self._suggest_cache[key] = suggest_base_name(title, author)
        return self._suggest_cache[key]

    def _group(self, title: str) -> str:
        if title not in self._group_cache:
            from ..text_clean import derive_group_name

            self._group_cache[title] = derive_group_name(title)
        return self._group_cache[title]

    # --- refreshing snapshots -------------------------------------------------
    _PANE_SECTIONS = {
        "tab-add": "source",
        "tab-queue": "queue",
        "tab-submissions": "submissions",
        "tab-library": "library",
        "tab-home": "repo",
    }

    def refresh_all(self, force: bool = False) -> None:
        sections = {"source", "queue", "repo"} | (self._loaded_sections & {"submissions", "library"})
        self.refresh_sections(sections, force=force)

    def refresh_sections(self, sections: set[str], force: bool = False) -> None:
        tokens: dict[str, int] = {}
        for section in sections:
            self._refresh_tokens[section] = self._refresh_tokens.get(section, 0) + 1
            tokens[section] = self._refresh_tokens[section]
        self._refresh_token += 1
        self.refresh_worker(tokens, set(sections), force)

    def ensure_pane_loaded(self, pane_id: str) -> None:
        section = self._PANE_SECTIONS.get(pane_id)
        if section and section not in self._loaded_sections:
            needed = {section}
            if section == "source":
                needed.add("queue")
            self.refresh_sections(needed)

    def _safe(self, func, default):
        try:
            return func() if func is not None else default
        except Exception:
            return default

    def refresh_worker(self, tokens: dict[str, int], sections: set[str], force: bool = False):
        def job() -> None:
            snapshot: dict = {"_sections": set(sections), "_tokens": dict(tokens)}
            if "source" in sections or "queue" in sections:
                snapshot["queue"] = self._safe(self.services.list_queue, [])
            if "source" in sections:
                snapshot["pdfs"] = self._safe(self.services.list_pdfs, [])
                snapshot["files"] = self._safe(getattr(self.services, "list_import_files", None), [])
                dup_fn = getattr(self.services, "duplicate_index", None)
                if force:
                    fetch_fn = getattr(self.services, "fetch_origin", None)
                    if fetch_fn:
                        self._safe(fetch_fn, None)
                if force or self._dup_index is None:
                    snapshot["duplicates"] = self._safe(dup_fn, {}) if dup_fn else {}
                else:
                    snapshot["duplicates"] = self._dup_index
            if "submissions" in sections:
                snapshot["submissions"] = self._safe(getattr(self.services, "list_submissions", None), [])
            if "library" in sections:
                snapshot["library"] = self._safe(lambda: self._call_library(""), [])
            if "repo" in sections:
                snapshot["repo"] = self._safe(getattr(self.services, "repo_status", None), {})
            self.call_from_thread(self._populate_snapshot, tokens, snapshot)

        return self.run_worker(job, thread=True, exclusive=False, group="refresh", name="refresh")

    def _call_library(self, query: str):
        fn = getattr(self.services, "list_library", None)
        return fn(query) if fn else []

    def _populate_snapshot(self, tokens: dict, snapshot: dict) -> None:
        sections = {
            section for section, token in (tokens or {}).items()
            if self._refresh_tokens.get(section) == token
        }
        if not sections:
            return
        snapshot = dict(snapshot)
        for key in list(snapshot):
            section = {"pdfs": "source", "files": "source", "duplicates": "source",
                       "queue": "queue", "submissions": "submissions",
                       "library": "library", "repo": "repo"}.get(key)
            if section and section not in sections:
                snapshot.pop(key, None)
        if "queue" in snapshot:
            self._queue_items = list(snapshot.get("queue") or [])
            self._loaded_sections.add("queue")
            self._populate_queue_table()
        if "source" in sections:
            self._pdfs = list(snapshot.get("pdfs") or [])
            self._files = list(snapshot.get("files") or [])
            if snapshot.get("duplicates") is not None:
                self._dup_index = snapshot.get("duplicates") or {}
            self._loaded_sections.add("source")
            self._rebuild_source_rows()
        if "submissions" in snapshot:
            self._submission_rows = list(snapshot.get("submissions") or [])
            self._loaded_sections.add("submissions")
            self._populate_submission_table()
        if "library" in snapshot:
            self._library_rows = list(snapshot.get("library") or [])
            self._loaded_sections.add("library")
            self._populate_library_table()
        if "repo" in snapshot:
            self._repo_status = snapshot.get("repo") or {}
            self._loaded_sections.add("repo")
            if not self._pending_commit_paths:
                self._pending_commit_paths = self._derive_pending_commit_paths()

        self._apply_role_visibility()
        try:
            active_pane = str(self.query_one(TabbedContent).active or "")
        except Exception:
            active_pane = ""
        try:
            focused = self.focused
        except Exception:
            focused = None
        focused_pane = None
        node = focused
        while node is not None:
            if isinstance(node, TabPane):
                focused_pane = node.id
                break
            node = node.parent
        if active_pane and focused_pane != active_pane:
            self._focus_pane_table(active_pane)
        self._update_dashboard()
        self._update_inspector()
        self._update_publish_plan()
        for widget_id, text in self._status_overrides.items():
            self._set_status(widget_id, text)
        self._status_overrides.clear()

    def _update_dashboard(self) -> None:
        counts: dict[str, int] = {}
        for item in self._queue_items:
            counts[item.get("status", "?")] = counts.get(item.get("status", "?"), 0) + 1
        valid_submissions = sum(1 for row in self._submission_rows if row.get("valid"))
        dirty = self._repo_status.get("count", 0)
        if dirty:
            next_step = "Local changes exist — review git status before commit/promote."
        elif counts.get("pending"):
            next_step = "Process selected queue items locally, then rebuild the index."
        elif valid_submissions and self.role == ROLE_MAINTAINER:
            next_step = "Review submissions, publish selected, commit staging, then promote."
        elif valid_submissions:
            next_step = "Validate a bundle and open its pull request."
        else:
            next_step = "Add books, then process them locally."
        self.query_one("#dashboard", Static).update(
            f"Role: {self.role} (UI only — git/GitHub permissions still apply)\n"
            f"Branch: {self._repo_status.get('branch', '?')} • dirty files: {dirty}\n"
            f"Queue: {counts or 'empty'} • submissions: "
            f"{len(self._submission_rows) if 'submissions' in self._loaded_sections else 'not loaded'} "
            f"({valid_submissions} valid) • library books: "
            f"{len(self._library_rows) if 'library' in self._loaded_sections else 'not loaded'}\n"
            f"Next: {next_step}"
        )

    # --- source rows / selection ---------------------------------------------
    @staticmethod
    def _key(kind: str, source) -> str:
        return f"{kind}\0{source}"

    def _queued_sources(self) -> set[tuple[str, str]]:
        return {
            (str(item.get("kind")), str(item.get("source")))
            for item in self._queue_items
            if item.get("status") in ("pending", "running")
        }

    @staticmethod
    def _norm_rel(value) -> str:
        import re as _re

        return _re.sub(r"\s+", " ", str(value or "").lower().replace("_", " ").replace("-", " ")).strip()

    @staticmethod
    def _norm_title(value) -> str:
        import re as _re

        text = _re.sub(r"\.(pdf|txt|epub|md|markdown)$", "", str(value or "").lower())
        text = _re.sub(r"\s+v\d+p\s*$", "", text)
        text = _re.sub(r"[^a-z0-9 ]+", " ", text.replace("_", " ").replace("-", " "))
        return _re.sub(r"\s+", " ", text).strip()

    def _dup_match_in(self, section: dict | None, gid: str, title: str, group: str, base: str) -> str | None:
        if not section:
            return None
        by_gid = section.get("by_gid") or {}
        if gid and gid in by_gid:
            return str(by_gid[gid])
        by_rel = section.get("by_rel") or {}
        candidate = self._norm_rel(f"{group}/{base} V1P.txt")
        if candidate in by_rel:
            return str(by_rel[candidate])
        prefix = self._norm_rel(f"{group}/{base} ") + " "
        for rel_key, rel in by_rel.items():
            if rel_key.startswith(prefix) and rel_key.endswith("p.txt"):
                return str(rel)
        needle = self._norm_title(title)
        if needle:
            for norm_title, _display, rel in section.get("titles") or []:
                if self._norm_title(norm_title) == needle:
                    return str(rel)
            from difflib import SequenceMatcher

            best_rel, best_score = None, 0.0
            for norm_title, _display, rel in section.get("titles") or []:
                score = SequenceMatcher(None, needle, self._norm_title(norm_title)).ratio()
                if score > best_score:
                    best_rel, best_score = str(rel), score
            if best_score >= 0.92:
                return best_rel
        return None

    def _duplicate_for_row(self, row: dict) -> tuple[str, str]:
        index = self._dup_index or {}
        gid = str(row.get("source")) if row.get("kind") == "gutenberg" else ""
        title = row.get("title", "")
        group, base = row.get("group", ""), row.get("base", "")
        for label, key in (("on origin", "origin"), ("local only", "local")):
            match = self._dup_match_in(index.get(key), gid, title, group, base)
            if match:
                return label, match
        if (row.get("kind"), str(row.get("source"))) in self._queued_sources():
            return "queued", ""
        if row.get("status") == "already saved":
            return "already saved", ""
        return {"pdf": "PDF", "file": "import file"}.get(str(row.get("kind")), "Gutenberg"), ""

    def _sync_table(self, table: DataTable, entries: list[tuple[str, tuple]]) -> None:
        """Sync rows by stable key without resetting cursor/scroll unnecessarily.

        Same keys/order: update only changed cells. Different keys/order:
        rebuild rows (keeping columns) and restore the cursor by key.
        """
        if len(table.ordered_columns) == 0:
            return
        old_keys = [str(row.key.value) for row in table.ordered_rows]
        new_keys = [key for key, _ in entries]
        cursor_key = old_keys[table.cursor_row] if old_keys and table.cursor_row < len(old_keys) else None
        cursor_column = table.cursor_column

        if old_keys == new_keys:
            columns = table.ordered_columns
            for key, cells in entries:
                try:
                    current = table.get_row(key)
                except Exception:
                    continue
                for index, (column, value) in enumerate(zip(columns, cells)):
                    if index >= len(current) or str(current[index]) != str(value):
                        table.update_cell(key, column.key, value, update_width=False)
            return

        table.clear(columns=False)
        for key, cells in entries:
            table.add_row(*cells, key=key)
        if cursor_key in new_keys:
            table.move_cursor(row=new_keys.index(cursor_key), column=cursor_column, animate=False, scroll=True)
        elif entries:
            row = min(table.cursor_row, len(entries) - 1)
            table.move_cursor(row=row, column=cursor_column, animate=False, scroll=False)

    def _rebuild_source_rows(self, keep_selection: bool = True) -> None:
        if not keep_selection:
            self._selection.clear()
        queued = self._queued_sources()
        rows: list[dict] = []
        if self._source_kind == "pdf":
            for path in self._pdfs:
                title = path.stem
                rows.append({
                    "key": self._key("pdf", str(path)), "kind": "pdf", "source": str(path),
                    "title": path.name, "author": self._group(title),
                    "group": self._group(title), "base": self._suggest(title),
                    "status": "queued" if ("pdf", str(path)) in queued else "PDF",
                })
        elif self._source_kind == "file":
            for path in self._files:
                rows.append({
                    "key": self._key("file", str(path)), "kind": "file", "source": str(path),
                    "title": path.name, "author": self._group(path.stem),
                    "group": self._group(path.stem), "base": self._suggest(path.stem),
                    "status": "queued" if ("file", str(path)) in queued else "import file",
                })
        else:
            for book in self._search_results:
                title = book.get("title", "?")
                author = ", ".join(a.get("name", "?") for a in book.get("authors", []))
                gid = str(book.get("id", "?"))
                status = "already saved" if book.get("already_saved") else "Gutenberg"
                rows.append({
                    "key": self._key("gutenberg", gid), "kind": "gutenberg", "source": gid,
                    "title": title, "author": author,
                    "group": self._group(title), "base": self._suggest(title, author),
                    "status": status,
                })

        for row in rows:
            dup_status, dup_detail = self._duplicate_for_row(row)
            row["status"] = dup_status
            row["dup_status"] = dup_status
            row["dup_detail"] = dup_detail

        self._source_rows = rows
        valid_keys = {row["key"] for row in rows}
        self._selection &= valid_keys

        table = self.query_one("#source-table", DataTable)
        self._sync_table(table, [
            (
                row["key"],
                (
                    "[x]" if row["key"] in self._selection else "[ ]",
                    row["title"], row["author"], row["base"], row["status"],
                ),
            )
            for row in rows
        ])
        self._update_action_labels()

    def _update_action_labels(self) -> None:
        count = len(self._selection)
        button = self.query_one("#add-selected", Button)
        button.label = (
            f"Queue {count} selected" if self.role == ROLE_MAINTAINER
            else f"Prepare {count}"
        )
        button.disabled = count == 0
        self._set_status("#source-status", f"{len(self._source_rows)} row(s) • {count} selected")

    def _current_source_row(self) -> dict | None:
        table = self.query_one("#source-table", DataTable)
        if table.row_count == 0:
            return None
        row = min(table.cursor_row, table.row_count - 1)
        return self._source_rows[row] if row < len(self._source_rows) else None

    def _toggle_current(self, table_id: str) -> None:
        if table_id == "source-table":
            row = self._current_source_row()
            if row:
                self._toggle_key(self._selection, row["key"])
                self._update_check_cell("#source-table", row["key"], self._selection)
                self._update_action_labels()
                self._update_inspector()
        elif table_id == "queue-table":
            item = self._current_queue_item()
            if item:
                self._toggle_key(self._queue_selection, str(item["id"]))
                self._update_check_cell("#queue-table", str(item["id"]), self._queue_selection)
        elif table_id == "submission-table":
            row = self._current_submission_row()
            if row:
                self._toggle_key(self._submission_selection, str(row["path"]))
                self._update_check_cell("#submission-table", str(row["path"]), self._submission_selection)
                self._update_publish_plan()
        elif table_id == "library-table":
            row = self._current_library_row()
            if row:
                self._toggle_key(self._library_selection, str(row["path"]))
                self._update_check_cell("#library-table", str(row["path"]), self._library_selection)

    @staticmethod
    def _toggle_key(keys: set[str], key: str) -> None:
        if key in keys:
            keys.remove(key)
        else:
            keys.add(key)

    def _update_check_cell(self, table_id: str, key: str, selected: set[str]) -> None:
        table = self.query_one(table_id, DataTable)
        if not table.ordered_columns:
            return
        column_key = table.ordered_columns[0].key
        value = "[x]" if key in selected else "[ ]"
        try:
            if table.row_count and str(table.get_row(key)[0]) != value:
                table.update_cell(key, column_key, value, update_width=False)
        except Exception:
            pass

    def _refresh_table_checks(self, table_id: str, selected: set[str]) -> None:
        table = self.query_one(table_id, DataTable)
        for row in list(table.ordered_rows):
            self._update_check_cell(table_id, str(row.key.value), selected)

    def _select_all_current(self) -> None:
        table_id = self.focused.id if self.focused else ""
        if table_id == "source-table":
            self._selection = {row["key"] for row in self._source_rows}
            self._refresh_table_checks("#source-table", self._selection)
            self._update_action_labels()
            self._update_inspector()
        elif table_id == "queue-table":
            self._queue_selection = {str(i["id"]) for i in self._queue_items}
            self._refresh_table_checks("#queue-table", self._queue_selection)
        elif table_id == "submission-table":
            self._submission_selection = {str(r["path"]) for r in self._submission_rows}
            self._refresh_table_checks("#submission-table", self._submission_selection)
        elif table_id == "library-table":
            self._library_selection = {str(r["path"]) for r in self._library_rows}
            self._refresh_table_checks("#library-table", self._library_selection)

    def _clear_current_selection(self) -> None:
        table_id = self.focused.id if self.focused else ""
        mapping = {
            "source-table": (self._selection, "#source-table"),
            "queue-table": (self._queue_selection, "#queue-table"),
            "submission-table": (self._submission_selection, "#submission-table"),
            "library-table": (self._library_selection, "#library-table"),
        }
        entry = mapping.get(table_id)
        if entry:
            selected, widget = entry
            selected.clear()
            self._refresh_table_checks(widget, selected)
            if table_id == "source-table":
                self._update_action_labels()

    def action_toggle_selection(self) -> None:
        focused = self.focused
        if isinstance(focused, DataTable):
            self._toggle_current(focused.id or "")

    def action_select_all(self) -> None:
        self._select_all_current()

    def action_clear_selection(self) -> None:
        self._clear_current_selection()

    def on_tabbed_content_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        pane_id = str(event.pane.id or "")
        self.ensure_pane_loaded(pane_id)
        if not self._focus_pane_table(pane_id):
            self.call_later(self._focus_pane_table, pane_id)

    def _update_inspector(self) -> None:
        row = self._current_source_row()
        inspector = self._widget_cache.get("#inspector")
        if inspector is None:
            inspector = self.query_one("#inspector", Static)
            self._widget_cache["#inspector"] = inspector
        if row is None:
            inspector.update("No row selected.")
            return
        selected = len(self._selection)
        inspector.update(
            f"{row['title']}\n"
            f"Author/group: {row['author']}\n"
            f"Suggested group: {row['group']}\n"
            f"Suggested base: {row['base']}\n"
            f"Status: {row['status']}\n"
            + (f"Duplicate: {row.get('dup_detail')}\n" if row.get("dup_detail") else "")
            + f"Selected: {selected} item(s)\n\n"
            "Contributor: Gutenberg selections become raw PR submissions.\n"
            "Maintainer: selections are queued for local processing."
        )

    # --- queue table -----------------------------------------------------------
    def _populate_queue_table(self) -> None:
        table = self.query_one("#queue-table", DataTable)
        self._queue_selection &= {str(i["id"]) for i in self._queue_items}
        self._sync_table(table, [
            (
                str(item["id"]),
                (
                    "[x]" if str(item["id"]) in self._queue_selection else "[ ]",
                    item.get("status", "?"),
                    f"{item.get('kind', '?')}:{item.get('source', '?')}",
                    f"{item.get('group') or ''} / {item.get('base') or ''}".strip(" /"),
                    str(item.get("attempts", 0)),
                    str(item.get("error") or "")[:60],
                ),
            )
            for item in self._queue_items
        ])
        self._set_status("#queue-status", f"{len(self._queue_items)} item(s) • {len(self._queue_selection)} selected")

    def _current_queue_item(self) -> dict | None:
        table = self.query_one("#queue-table", DataTable)
        if table.row_count == 0:
            return None
        row = min(table.cursor_row, table.row_count - 1)
        return self._queue_items[row] if row < len(self._queue_items) else None

    # --- submissions table ------------------------------------------------------
    def _populate_submission_table(self) -> None:
        table = self.query_one("#submission-table", DataTable)
        self._submission_selection &= {str(r["path"]) for r in self._submission_rows}
        self._sync_table(table, [
            (
                str(row["path"]),
                (
                    "[x]" if str(row["path"]) in self._submission_selection else "[ ]",
                    str(row.get("gutenberg_id", "?")),
                    Path(str(row.get("path", ""))).name,
                    str(row.get("sha256", "")),
                    "yes" if row.get("valid") else "NO",
                    "; ".join(row.get("problems") or [])[:80],
                ),
            )
            for row in self._submission_rows
        ])
        self._set_status(
            "#submission-status",
            f"{len(self._submission_rows)} bundle(s) • {len(self._submission_selection)} selected",
        )
        self._update_publish_plan()

    def _current_submission_row(self) -> dict | None:
        table = self.query_one("#submission-table", DataTable)
        if table.row_count == 0:
            return None
        row = min(table.cursor_row, table.row_count - 1)
        return self._submission_rows[row] if row < len(self._submission_rows) else None

    def _derive_pending_commit_paths(self) -> list[str]:
        """Candidate publish paths from git status (index + books + submissions)."""
        paths: list[str] = []
        for entry in self._repo_status.get("changed") or []:
            raw = str(entry)
            path = raw[3:].strip() if len(raw) > 3 and raw[2] == " " else raw.strip()
            if not path:
                continue
            if path == "index.json" or path.startswith("submissions/"):
                paths.append(path)
            elif path.endswith("/") and path.split("/", 1)[0] not in {".github", "tools"}:
                paths.append(path)  # untracked book folder (git collapses it to a directory)
            elif path.endswith((".txt", ".meta.json")) and "/" in path:
                top = path.split("/", 1)[0]
                if top not in {".github", "tools"}:
                    paths.append(path)
        return paths

    def _update_publish_plan(self) -> None:
        plan_widget = self.query_one("#publish-plan", Static)
        selected = [r for r in self._submission_rows if str(r["path"]) in self._submission_selection]
        current = selected or ([self._current_submission_row()] if self._current_submission_row() else [])
        lines: list[str] = []
        if current:
            lines.append("Selected bundle(s):")
            for row in current:
                title = row.get("title") or f"Gutenberg #{row.get('gutenberg_id', '?')}"
                lines.append(
                    f"  #{row.get('gutenberg_id', '?')} {title} — valid={row.get('valid')} "
                    f"sha={str(row.get('sha256', ''))[:12]} folder={Path(str(row.get('path', ''))).name}"
                )
                for problem in (row.get("problems") or [])[:3]:
                    lines.append(f"    ! {problem}")
        else:
            lines.append("No bundle selected — select one above to preview its publish plan.")

        if self.role == ROLE_CONTRIBUTOR:
            lines.append("Contributor next step: validate, then Open pull request (raw text only).")
        else:
            lines.append("Maintainer steps: Publish (verify+clean) → Rebuild index.json → Commit staging → Promote main.")
            if self._pending_commit_paths:
                lines.append(f"Pending commit paths ({len(self._pending_commit_paths)}):")
                for path in self._pending_commit_paths[:12]:
                    lines.append(f"  {path}")
                if len(self._pending_commit_paths) > 12:
                    lines.append(f"  … and {len(self._pending_commit_paths) - 12} more")
            else:
                lines.append("Pending commit paths: none detected in git status.")
        plan_widget.update("\n".join(lines))

    # --- library table ----------------------------------------------------------
    def _populate_library_table(self) -> None:
        table = self.query_one("#library-table", DataTable)
        self._library_selection &= {str(r["path"]) for r in self._library_rows}
        self._sync_table(table, [
            (
                str(row["path"]),
                (
                    "[x]" if str(row["path"]) in self._library_selection else "[ ]",
                    row.get("group", ""),
                    row.get("name", ""),
                    " ".join(str(row.get("title", "")).split()),
                    " ".join(str(row.get("author", "")).split()),
                ),
            )
            for row in self._library_rows
        ])
        self._set_status("#library-status", f"{len(self._library_rows)} book(s) • {len(self._library_selection)} selected")

    def _current_library_row(self) -> dict | None:
        table = self.query_one("#library-table", DataTable)
        if table.row_count == 0:
            return None
        row = min(table.cursor_row, table.row_count - 1)
        return self._library_rows[row] if row < len(self._library_rows) else None

    # --- events -----------------------------------------------------------------
    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "role-select" and not self._setting_role:
            new_role = str(event.value)
            if new_role == self.role:
                return
            if new_role == ROLE_MAINTAINER:
                def _after(confirmed: bool) -> None:
                    if not confirmed:
                        self._setting_role = True
                        event.select.value = self.role
                        self._setting_role = False
                        return
                    self._switch_role(new_role)

                self.confirm_action(
                    "Maintainer mode changes only this UI. It does not grant GitHub or git "
                    "permissions; publish/commit/promote still need your credentials and "
                    "will ask again before acting.\n\nContinue?",
                    "Switch to maintainer",
                    _after,
                )
                return
            self._switch_role(new_role)
        elif event.select.id == "source-kind" and not self._setting_role:
            self._source_kind = str(event.value)
            self._apply_source_control_visibility()
            self._rebuild_source_rows(keep_selection=False)
            self._update_inspector()

    def _switch_role(self, new_role: str) -> None:
        self.role = new_role
        if self._owns_services:
            self.services = default_services(self.role)
        self._apply_role_visibility()
        self.refresh_all()

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.data_table.id == "source-table":
            self._update_inspector()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id == "source-table":
            self._toggle_current("source-table")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        button = event.button.id
        tabs = self.query_one(TabbedContent)
        if button == "go-add":
            tabs.active = "tab-add"
        elif button == "go-queue":
            tabs.active = "tab-queue"
        elif button == "go-submissions":
            tabs.active = "tab-submissions"
        elif button == "go-library":
            tabs.active = "tab-library"
        elif button == "health":
            self.health_worker()
        elif button == "cache-stats":
            self.cache_worker()
        elif button == "refresh-sources":
            if self._source_kind == "gutenberg":
                self._start_search()
            else:
                self.refresh_all(force=True)
        elif button == "search":
            self._start_search()
        elif button == "select-all":
            self._selection = {row["key"] for row in self._source_rows}
            self._refresh_table_checks("#source-table", self._selection)
            self._update_action_labels()
            self._update_inspector()
        elif button == "clear-selection":
            self._selection.clear()
            self._refresh_table_checks("#source-table", self._selection)
            self._update_action_labels()
        elif button == "add-selected":
            self.add_selected()
        elif button == "run-queue":
            self.start_queue_worker()
        elif button == "cancel-queue":
            self.cancel_queue()
        elif button == "retry-selected":
            self.retry_selected()
        elif button == "remove-selected":
            self.remove_selected()
        elif button == "clear-done":
            count = self.services.clear_done()
            self._set_status("#queue-status", f"Removed {count} completed item(s).")
            self.refresh_all()
        elif button == "prepare-submission":
            self.prepare_from_input()
        elif button == "validate-submission":
            self.validate_selected_submissions()
        elif button == "open-pr":
            self.open_selected_pr()
        elif button == "publish-selected":
            self.publish_selected()
        elif button == "rebuild":
            self.rebuild_index()
        elif button == "commit-staging":
            self.commit_staging()
        elif button == "promote-main":
            self.promote_main()
        elif button == "library-search":
            self.library_search_worker(self.query_one("#library-query", Input).value)
        elif button == "library-rebuild":
            self.rebuild_index()
        elif button == "rename-group":
            self.rename_selected_group()
        elif button == "renumber-group":
            self.renumber_selected_group()
        elif button == "delete-books":
            self.delete_selected_books()
        elif button == "restore-backups":
            self.restore_backups_clicked()
        elif button == "restore-git":
            self.restore_git_clicked()

    def _focus_pane_table(self, pane_id: str) -> bool:
        selectors = {
            "tab-add": "#source-table",
            "tab-queue": "#queue-table",
            "tab-submissions": "#submission-table",
            "tab-library": "#library-table",
        }
        selector = selectors.get(pane_id)
        if not selector:
            return False
        try:
            self.focus_table(selector)
            return getattr(self.focused, "id", None) == selector[1:]
        except Exception:
            return False

    def focus_table(self, selector: str) -> None:
        try:
            self.query_one(selector, DataTable).focus()
        except Exception:
            pass

    def action_help(self) -> None:
        self.push_screen(HelpModal())

    # --- search -----------------------------------------------------------------
    def _start_search(self) -> None:
        if self._source_kind != "gutenberg":
            self._set_status("#source-status", "Search is available in Gutenberg mode.")
            return
        query = self.query_one("#query", Input).value.strip()
        if not query:
            self._set_status("#source-status", "Enter a title or author first.")
            return
        backend = str(self.query_one("#search-backend", Select).value)
        self._set_status("#source-status", f"Searching {backend} for '{query}'…")
        self.search_worker(backend, query)

    @work(thread=True, exclusive=True, group="search")
    def search_worker(self, source: str, query: str) -> None:
        language = None
        try:
            results = _call_adapt(self.services.search_books, source, query, language=language)
            error = None
        except Exception as e:
            results, error = [], str(e)
        self.call_from_thread(self._show_search_results, list(results or []), error)

    def _show_search_results(self, results: list[dict], error: str | None) -> None:
        self._search_results = results
        self._source_kind = "gutenberg"
        kind_select = self.query_one("#source-kind", Select)
        if kind_select.value != "gutenberg":
            self._setting_role = True
            kind_select.value = "gutenberg"
            self._setting_role = False
        self._rebuild_source_rows(keep_selection=False)
        self._set_status("#source-status", f"Error: {error}" if error else f"{len(results)} result(s)")

    # --- add / prepare ------------------------------------------------------------
    def _selected_source_rows(self) -> list[dict]:
        return [row for row in self._source_rows if row["key"] in self._selection]

    def add_selected(self) -> None:
        rows = self._selected_source_rows()
        if not rows:
            self.focus_table("#source-table")
            self._set_status("#source-status", "Select at least one row first (Space toggles).")
            return
        bulk_group = self.query_one("#bulk-group", Input).value.strip()
        bulk_base = self.query_one("#bulk-base", Input).value.strip()

        if self.role == ROLE_CONTRIBUTOR:
            gutenberg = [row for row in rows if row["kind"] == "gutenberg"]
            if len(gutenberg) != len(rows):
                self._set_status(
                    "#source-status",
                    "Contributors can only submit Gutenberg books. PDFs/files stay on the maintainer path.",
                )
                return
            if bulk_base and len(gutenberg) > 1:
                self._set_status("#source-status", "A single base override only applies to one selection.")
                return
            duplicates = [r for r in gutenberg if r.get("dup_status") in ("on origin", "local only")]
            if duplicates:
                first = duplicates[0]
                self._set_status(
                    "#source-status",
                    f"Already in the library ({first.get('dup_status')}): {first.get('dup_detail') or first.get('title')}",
                )
                return
            if bulk_group or bulk_base:
                self._set_status(
                    "#source-status",
                    "Group/base overrides are ignored for raw submissions; the maintainer assigns them at publish.",
                )
            self.prepare_ids([row["source"] for row in gutenberg])
            return

        entries = []
        if bulk_base and len(rows) > 1:
            self._set_status("#source-status", "A single base override only applies to one selection; clear it or select one book.")
            return
        for row in rows:
            entries.append({
                "kind": row["kind"],
                "source": row["source"],
                "group": bulk_group or row["group"],
                "base": bulk_base if (bulk_base and len(rows) == 1) else row["base"],
            })
        def _enqueue_now() -> None:
            enqueue_many = getattr(self.services, "enqueue_many", None)
            if enqueue_many:
                added = enqueue_many(entries)
            else:
                added = [self.services.enqueue(e["kind"], e["source"], e["group"], e["base"]) for e in entries]
            self._set_status("#source-status", f"Queued {len(added)} item(s). Processing is local only.")
            self.refresh_all()

        duplicates = [r for r in rows if r.get("dup_status") in ("on origin", "local only")]
        if duplicates:
            detail = "\n".join(f"  {r.get('dup_status')}: {r.get('dup_detail') or r.get('title')}" for r in duplicates[:8])

            def _after(confirmed: bool) -> None:
                if confirmed:
                    _enqueue_now()
                else:
                    self._set_status("#source-status", "Queue cancelled — duplicate(s) selected.")

            self.confirm_action(
                f"{len(duplicates)} selected book(s) already exist in the library:\n{detail}\n\nQueue anyway?",
                "Queue anyway",
                _after,
            )
            return
        _enqueue_now()

    def prepare_from_input(self) -> None:
        raw = self.query_one("#submission-ids", Input).value.strip()
        ids = [part.strip() for part in raw.replace(";", ",").split(",") if part.strip()]
        if not ids:
            ids = [row["source"] for row in self._selected_source_rows() if row["kind"] == "gutenberg"]
        if not ids:
            self._set_status("#submission-status", "Enter Gutenberg ID(s) or select books in Add books.")
            return
        self.prepare_ids(ids)

    def prepare_ids(self, ids: list[str]) -> None:
        prepare = getattr(self.services, "prepare_submission", None)
        if prepare is None:
            self._set_status("#submission-status", "Submission preparation is unavailable in this configuration.")
            return
        self._set_status("#submission-status", f"Preparing {len(ids)} submission(s)…")
        self.prepare_worker([str(i) for i in ids])

    @work(thread=True, exclusive=True, group="submission")
    def prepare_worker(self, ids: list[str]) -> None:
        prepare = getattr(self.services, "prepare_submission")
        created, errors = [], []
        for gid in ids:
            try:
                created.append(str(prepare(gid)))
            except Exception as e:
                errors.append(f"#{gid}: {e}")
        self.call_from_thread(self._after_prepare, created, errors)

    def _after_prepare(self, created: list[str], errors: list[str]) -> None:
        if created:
            self._submission_selection.update(created)
        message = f"Prepared {len(created)} submission(s)."
        if errors:
            message += " Failed: " + "; ".join(errors)
        self._set_status("#submission-status", message)
        self.query_one("#submission-log", Log).write_line(message)
        self.refresh_all()

    # --- queue processing ---------------------------------------------------------
    def start_queue_worker(self) -> None:
        ids = sorted(self._queue_selection) or None
        if ids:
            total = len(ids)
        else:
            total = sum(1 for i in self._queue_items if i.get("status") == "pending")
        self._queue_total = max(1, total)
        self._queue_completed = set()
        self._queue_last_stage = ""
        self._queue_started_at = time.monotonic()
        self._queue_last_event_at = self._queue_started_at
        self._queue_cancel_event = threading.Event()
        if self._queue_timer is None:
            self._queue_timer = self.set_interval(0.5, self._tick_queue_clock)
        progress = self.query_one("#queue-progress", ProgressBar)
        progress.total = self._queue_total
        progress.progress = 0
        self._set_status("#queue-status", "Processing selected locally (no commit/push/publish)…")
        self.query_one("#queue-current", Static).update("Starting…")
        self.query_one("#queue-log", Log).write_line("Processing started…")
        self.queue_worker(ids, self._queue_cancel_event)

    def action_run_queue(self) -> None:
        self.start_queue_worker()

    def _tick_queue_clock(self) -> None:
        if self._queue_started_at is None:
            return
        elapsed = time.monotonic() - self._queue_started_at
        ago = time.monotonic() - (self._queue_last_event_at or self._queue_started_at)
        current = self.query_one("#queue-current", Static)
        base = str(current.render())
        if "•" in base:
            base = base.split(" • ")[0]
        current.update(f"{base} • {elapsed:.0f}s elapsed • last update {ago:.0f}s ago")

    @work(thread=True, exclusive=True, group="queue")
    def queue_worker(self, ids: list[str] | None, cancel_event=None) -> None:
        last_forward = {"at": 0.0, "stage": "", "pct": -1}

        def progress(result):
            self.call_from_thread(self._queue_progress, result)

        def on_event(event):
            stage = str(event.get("stage", ""))
            current, total = event.get("current"), event.get("total")
            pct = int(100 * current / total) if isinstance(current, (int, float)) and total else -1
            now = time.monotonic()
            if stage == last_forward["stage"] and pct == last_forward["pct"] and now - last_forward["at"] < 0.25:
                return
            last_forward.update({"at": now, "stage": stage, "pct": pct})
            self.call_from_thread(self._queue_event, event)

        try:
            results = _call_adapt(
                self.services.run_queue, ids=ids, progress=progress, event=on_event, cancel_event=cancel_event,
            )
            error = None
        except Exception as e:
            results, error = [], str(e)
        self.call_from_thread(self._after_queue, list(results or []), error)

    def _queue_event(self, event: dict) -> None:
        self._queue_last_event_at = time.monotonic()
        stage = str(event.get("stage", "working"))
        item_id = str(event.get("id") or "")
        current_value, total_value = event.get("current"), event.get("total")
        amount = ""
        if isinstance(current_value, (int, float)):
            amount = f" ({int(current_value)}/{total_value or '?'})"
        elapsed = (time.monotonic() - self._queue_started_at) if self._queue_started_at else 0
        self.query_one("#queue-current", Static).update(
            f"{event.get('kind', '')}:{event.get('source', '')} — {stage}{amount} • {elapsed:.0f}s"
        )
        if stage != self._queue_last_stage:
            self._queue_last_stage = stage
            self.query_one("#queue-log", Log).write_line(
                f"{stage}: {event.get('message') or event.get('source')}"
            )
        # Live-update this row's status cell (column 1) without rebuilding the table.
        table = self.query_one("#queue-table", DataTable)
        if item_id and table.ordered_columns:
            try:
                table.update_cell(item_id, table.ordered_columns[1].key, stage, update_width=False)
            except Exception:
                pass
        if stage in ("done", "failed") and item_id:
            self._queue_completed.add(item_id)
            self.query_one("#queue-progress", ProgressBar).update(
                total=self._queue_total, progress=min(len(self._queue_completed), self._queue_total),
            )

    def _queue_progress(self, result) -> None:
        item, path, error = result
        item_id = str(item.get("id") or "")
        if item_id:
            self._queue_completed.add(item_id)
            self.query_one("#queue-progress", ProgressBar).update(
                total=self._queue_total, progress=min(len(self._queue_completed), self._queue_total),
            )
        log = self.query_one("#queue-log", Log)
        if error:
            log.write_line(f"FAILED {item.get('kind')}:{item.get('source')} — {error}")
        else:
            log.write_line(f"OK {item.get('kind')}:{item.get('source')} -> {path}")
        self._set_status("#queue-status", f"Last: {item.get('id')} {'failed' if error else 'done'}")

    def _after_queue(self, results: list, error: str | None) -> None:
        if self._queue_timer is not None:
            self._queue_timer.stop()
            self._queue_timer = None
        self._queue_started_at = None
        self._queue_cancel_event = None
        if error:
            self._set_status("#queue-status", f"Processing failed: {error}")
            self.query_one("#queue-log", Log).write_line(f"FAILED: {error}")
        else:
            failures = sum(1 for _, _, err in results if err)
            stopped = " (stopped after current item)" if len(results) < self._queue_total else ""
            self._set_status(
                "#queue-status",
                f"Processed {len(results)} item(s), {failures} failed{stopped}. Local only — not indexed/committed.",
            )
        self._status_overrides["#queue-status"] = self.query_one("#queue-status", Static).render().__str__()
        self.refresh_all()

    def cancel_queue(self) -> None:
        if self._queue_cancel_event is not None:
            self._queue_cancel_event.set()
            self._set_status("#queue-status", "Stop requested — finishes the current item, then stops.")
            self.query_one("#queue-log", Log).write_line("Stop requested after current item…")
        else:
            self._set_status("#queue-status", "Nothing is processing.")

    def retry_selected(self) -> None:
        ids = sorted(self._queue_selection) or None
        count = _call_adapt(self.services.retry_failed, ids)
        self._set_status("#queue-status", f"Reset {count} failed item(s) to pending.")
        self.refresh_all()

    def remove_selected(self) -> None:
        fn = getattr(self.services, "remove_queue", None)
        if fn is None:
            self._set_status("#queue-status", "Remove is unavailable in this configuration.")
            return
        count = fn(sorted(self._queue_selection))
        self._queue_selection.clear()
        self._set_status("#queue-status", f"Removed {count} item(s).")
        self.refresh_all()

    # --- submissions ---------------------------------------------------------------
    def validate_selected_submissions(self) -> None:
        fn = getattr(self.services, "validate_submission", None)
        if fn is None:
            self._set_status("#submission-status", "Validation is unavailable in this configuration.")
            return
        paths = sorted(self._submission_selection) or [r["path"] for r in self._submission_rows]
        if not paths:
            self._set_status("#submission-status", "No submission bundles found.")
            return
        self.validate_worker(paths)

    @work(thread=True, exclusive=True, group="submission")
    def validate_worker(self, paths: list[str]) -> None:
        fn = getattr(self.services, "validate_submission")
        lines = []
        for path in paths:
            problems = fn(Path(path))
            lines.append(f"{'OK  ' if not problems else 'FAIL'} {Path(path).name}" + (f": {'; '.join(problems)}" if problems else ""))
        self.call_from_thread(self._after_validate, lines)

    def _after_validate(self, lines: list[str]) -> None:
        log = self.query_one("#submission-log", Log)
        for line in lines:
            log.write_line(line)
        self._set_status("#submission-status", lines[-1] if lines else "Validated.")

    def open_selected_pr(self) -> None:
        fn = getattr(self.services, "open_submission_pr", None)
        if fn is None:
            self._set_status("#submission-status", "Opening a PR is unavailable in this configuration.")
            return
        paths = sorted(self._submission_selection)
        if len(paths) != 1:
            self._set_status("#submission-status", "Select exactly one bundle to open its PR.")
            return
        self.open_pr_worker(paths[0])

    @work(thread=True, exclusive=True, group="submission")
    def open_pr_worker(self, path: str) -> None:
        fn = getattr(self.services, "open_submission_pr")
        try:
            result = fn(Path(path))
            error = None
        except Exception as e:
            result, error = "", str(e)
        self.call_from_thread(self._after_open_pr, result, error)

    def _after_open_pr(self, result: str, error: str | None) -> None:
        message = f"Failed: {error}" if error else f"Pull request ready: {result}"
        self._set_status("#submission-status", message)
        self.query_one("#submission-log", Log).write_line(message)

    def publish_selected(self) -> None:
        fn = self._maintainer_fn("publish_submissions")
        if fn is None:
            return
        paths = sorted(self._submission_selection)
        if not paths:
            self._set_status("#submission-status", "Select at least one submission bundle.")
            return

        def _after(confirmed: bool) -> None:
            if not confirmed:
                self._set_status("#submission-status", "Publish cancelled.")
                return
            self.publish_worker(paths)

        self.confirm_action(
            f"Publish {len(paths)} submission(s)? This verifies provenance, cleans the text, "
            "writes library files and removes the staging bundles. It does not commit or push.",
            "Publish",
            _after,
        )

    @work(thread=True, exclusive=True, group="submission")
    def publish_worker(self, paths: list[str]) -> None:
        fn = getattr(self.services, "publish_submissions")
        try:
            targets = [Path(p) for p in paths]
            written = [str(p) for p in fn([Path(p) for p in paths])]
            error = None
        except Exception as e:
            written, error = [], str(e)
        self.call_from_thread(self._after_publish, targets, written, error)

    def _after_publish(self, submission_paths: list[Path], written: list[str], error: str | None) -> None:
        if error:
            self._set_status("#submission-status", f"Publish failed: {error}")
            return
        self._pending_commit_paths = list(written) + [str(p) for p in submission_paths]
        self._submission_selection.clear()
        self._set_status(
            "#submission-status",
            f"Published {len(written)} book(s) locally. Next: Rebuild index, then Commit staging.",
        )
        self.query_one("#submission-log", Log).write_line(f"Published: {', '.join(written)}")
        self._status_overrides["#submission-status"] = self.query_one("#submission-status", Static).render().__str__()
        self.refresh_all()

    def rebuild_index(self) -> None:
        self._set_status("#submission-status", "Rebuilding index…")
        self._set_status("#library-status", "Rebuilding index…")
        self.rebuild_worker()

    @work(thread=True, exclusive=True, group="index")
    def rebuild_worker(self) -> None:
        try:
            count = self.services.rebuild_index()
            error = None
        except Exception as e:
            count, error = 0, str(e)
        self.call_from_thread(self._after_rebuild, count, error)

    def _after_rebuild(self, count: int, error: str | None) -> None:
        if error:
            message = f"Rebuild index failed: {error}"
        else:
            message = f"Wrote {count} book(s) to index.json (local only — not committed)."
        self._set_status_next_refresh("#submission-status", message)
        self._set_status("#library-status", message)
        self.refresh_all()

    def commit_staging(self) -> None:
        fn = self._maintainer_fn("commit_paths")
        if fn is None:
            return
        paths = list(self._pending_commit_paths)
        if not paths:
            self._set_status(
                "#submission-status",
                "Nothing staged by this TUI session. Publish selected submissions first; "
                "otherwise use the CLI/git for existing local changes.",
            )
            return
        from .. import config

        manifest_path = str(config.MANIFEST_PATH)
        if manifest_path not in paths:
            paths.append(manifest_path)

        def _after(confirmed: bool) -> None:
            if not confirmed:
                self._set_status("#submission-status", "Commit cancelled.")
                return
            self.commit_worker(paths)

        self.confirm_action(
            f"Commit {len(paths)} path(s) to the current staging branch and push?\n\n"
            + "\n".join(paths[:12]),
            "Commit and push staging",
            _after,
        )

    @work(thread=True, exclusive=True, group="submission")
    def commit_worker(self, paths: list[str]) -> None:
        fn = getattr(self.services, "commit_paths")
        try:
            result = fn(paths, "Publish submissions", push=True)
            error = None
        except Exception as e:
            result, error = {}, str(e)
        self.call_from_thread(self._after_commit, result, error)

    def _after_commit(self, result: dict, error: str | None) -> None:
        if error:
            self._set_status("#submission-status", f"Commit/push failed: {error}")
            return
        self._pending_commit_paths.clear()
        message = f"Committed on {result.get('branch', '?')} and pushed to staging."
        self._set_status("#submission-status", message)
        self.query_one("#submission-log", Log).write_line(message)
        self.refresh_all()

    def promote_main(self) -> None:
        fn = self._maintainer_fn("promote_staging")
        if fn is None:
            return

        def _after(confirmed: bool) -> None:
            if not confirmed:
                self._set_status("#submission-status", "Promote cancelled.")
                return
            self.promote_worker()

        self.confirm_action(
            "Promote origin/staging to main and push?\n\n"
            "GitHub Pages serves main, so promoted books become available in-game after redeploy.",
            "Promote to main",
            _after,
        )

    @work(thread=True, exclusive=True, group="submission")
    def promote_worker(self) -> None:
        fn = getattr(self.services, "promote_staging")
        try:
            result = fn()
            error = None
        except Exception as e:
            result, error = {}, str(e)
        self.call_from_thread(self._after_promote, result, error)

    def _after_promote(self, result: dict, error: str | None) -> None:
        if error:
            self._set_status("#submission-status", f"Promote failed: {error}")
            return
        message = f"Promoted {result.get('merged', 'staging -> main')} and pushed."
        self._set_status("#submission-status", message)
        self.query_one("#submission-log", Log).write_line(message)
        self.refresh_all()

    # --- library ---------------------------------------------------------------------
    @work(thread=True, exclusive=True, group="library")
    def library_search_worker(self, query: str) -> None:
        try:
            rows = self._call_library(query)
            error = None
        except Exception as e:
            rows, error = [], str(e)
        self.call_from_thread(self._after_library_search, rows, error)

    def _after_library_search(self, rows: list[dict], error: str | None) -> None:
        self._library_rows = list(rows or [])
        self._populate_library_table()
        self._set_status("#library-status", f"Error: {error}" if error else f"{len(rows)} book(s)")

    def delete_selected_books(self) -> None:
        if self.role != ROLE_MAINTAINER:
            self._set_status("#library-status", "Denied: library deletion is a maintainer action.")
            return
        fn = getattr(self.services, "delete_books", None)
        if fn is None:
            self._set_status("#library-status", "Delete is unavailable in this configuration.")
            return
        paths = sorted(self._library_selection)
        if not paths:
            self._set_status("#library-status", "Select at least one book.")
            return

        def _after(confirmed: bool) -> None:
            if not confirmed:
                return
            self._set_status("#library-status", "Deleting selected books (backing up first)…")
            self.delete_worker(paths)

        self.confirm_action(
            f"Delete {len(paths)} selected book(s)? Backups are written first, then the index is rebuilt.",
            "Delete books",
            _after,
        )

    @work(thread=True, exclusive=True, group="library-delete")
    def delete_worker(self, paths: list[str]) -> None:
        fn = getattr(self.services, "delete_books")
        try:
            count = fn([Path(p) for p in paths])
            error = None
        except Exception as e:
            count, error = 0, str(e)
        self.call_from_thread(self._after_delete, count, error)

    def _after_delete(self, count: int, error: str | None) -> None:
        if error:
            self._set_status("#library-status", f"Delete failed: {error}")
            return
        self._library_selection.clear()
        self._set_status_next_refresh("#library-status", f"Deleted {count} book(s) (backed up first).")
        self.refresh_all()

    def rename_selected_group(self) -> None:
        if self.role != ROLE_MAINTAINER:
            self._set_status("#library-status", "Denied: renaming groups is a maintainer action.")
            return
        fn = getattr(self.services, "rename_group", None)
        row = self._current_library_row()
        new_name = self.query_one("#rename-group-input", Input).value.strip()
        if fn is None or row is None or not new_name:
            self._set_status("#library-status", "Select a book and enter a new group name.")
            return

        def _after(confirmed: bool) -> None:
            if not confirmed:
                return
            fn(row["group"], new_name)
            self._set_status("#library-status", f"Renamed group to {new_name}.")
            self.refresh_all()

        self.confirm_action(
            f"Rename group '{row['group']}' to '{new_name}'?", "Rename group", _after
        )

    def restore_backups_clicked(self) -> None:
        fn = self._maintainer_fn("restore_backups", "#library-status")
        if fn is None:
            return
        self._set_status("#library-status", "Restoring missing files from backups…")
        self.restore_backups_worker()

    @work(thread=True, exclusive=True, group="library-restore")
    def restore_backups_worker(self) -> None:
        fn = getattr(self.services, "restore_backups")
        try:
            restored = fn()
            count = len(restored)
            rebuilt = self.services.rebuild_index()
            error = None
        except Exception as e:
            count, rebuilt, error = 0, 0, str(e)
        self.call_from_thread(self._after_restore_backups, count, rebuilt, error)

    def _after_restore_backups(self, count: int, rebuilt: int, error: str | None) -> None:
        if error:
            self._set_status("#library-status", f"Restore from backups failed: {error}")
            return
        self._set_status_next_refresh(
            "#library-status",
            f"Restored {count} missing file(s) from backups; index rebuilt ({rebuilt} books).",
        )
        self.refresh_all()

    def restore_git_clicked(self) -> None:
        fn = self._maintainer_fn("restore_from_git", "#library-status")
        if fn is None:
            return

        def _after(confirmed: bool) -> None:
            if not confirmed:
                self._set_status("#library-status", "Restore tracked cancelled.")
                return
            self.restore_git_worker()

        self.confirm_action(
            "Restore all tracked files to the last committed state?\n\n"
            "This discards uncommitted tracked deletions and modifications in the "
            "library (including index.json). Untracked files are left alone.",
            "Restore tracked files",
            _after,
        )

    @work(thread=True, exclusive=True, group="library-restore")
    def restore_git_worker(self) -> None:
        fn = getattr(self.services, "restore_from_git")
        try:
            result = fn()
            rebuilt = self.services.rebuild_index()
            error = None
        except Exception as e:
            result, rebuilt, error = {}, 0, str(e)
        self.call_from_thread(self._after_restore_git, result, rebuilt, error)

    def _after_restore_git(self, result: dict, rebuilt: int, error: str | None) -> None:
        if error:
            self._set_status("#library-status", f"Restore tracked failed: {error}")
            return
        before = (result.get("before") or {}).get("count", "?")
        self._set_status_next_refresh(
            "#library-status",
            f"Tracked files restored (was {before} dirty); index rebuilt ({rebuilt} books).",
        )
        self.refresh_all()

    def renumber_selected_group(self) -> None:
        if self.role != ROLE_MAINTAINER:
            self._set_status("#library-status", "Denied: renumbering is a maintainer action.")
            return
        fn = getattr(self.services, "renumber_group", None)
        row = self._current_library_row()
        if fn is None or row is None:
            self._set_status("#library-status", "Select a book in the group to renumber.")
            return
        count = fn(row["group"])
        self._set_status("#library-status", f"Renumbered {count} file(s) in {row['group']}.")
        self.refresh_all()

    # --- home tools -------------------------------------------------------------------
    @work(thread=True, exclusive=True, group="tools")
    def health_worker(self) -> None:
        fn = getattr(self.services, "health_check", None)
        try:
            lines = fn() if fn else ["Health check unavailable."]
            error = None
        except Exception as e:
            lines, error = [], str(e)
        self.call_from_thread(self._after_health, lines, error)

    def _after_health(self, lines: list[str], error: str | None) -> None:
        log = self.query_one("#home-log", Log)
        for line in lines:
            log.write_line(line)
        if error:
            log.write_line(f"Health check failed: {error}")

    @work(thread=True, exclusive=True, group="tools")
    def cache_worker(self) -> None:
        fn = getattr(self.services, "cache_stats", None)
        try:
            line = fn() if fn else "Cache stats unavailable."
            error = None
        except Exception as e:
            line, error = "", str(e)
        self.call_from_thread(self._after_cache, line, error)

    def _after_cache(self, line: str, error: str | None) -> None:
        self.query_one("#home-log", Log).write_line(f"Failed: {error}" if error else line)


class HelpModal(ModalScreen[None]):
    def compose(self) -> ComposeResult:
        with Vertical(id="help-dialog"):
            yield Static(HELP_TEXT)
            yield Button("Close", id="help-close", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)
