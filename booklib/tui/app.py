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

from textual import events, work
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
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("ctrl+r", "run_queue", "Process selected"),
        ("question_mark", "help", "Help"),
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
        self._setting_role = False
        self._refresh_token = 0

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
                    yield Button("Processing queue", id="go-queue")
                    yield Button("Submissions / PR", id="go-submissions")
                    yield Button("Library", id="go-library")
                with Horizontal(classes="buttons"):
                    yield Button("Run health check", id="health")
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
                    yield Button("Refresh sources", id="refresh-sources")
                with Horizontal(classes="main-split"):
                    with Vertical(classes="main-column"):
                        yield DataTable(id="source-table")
                        with Horizontal(classes="buttons"):
                            yield Button("Select all filtered", id="select-all")
                            yield Button("Clear selection", id="clear-selection")
                            yield Button("Add selected to queue", id="add-selected", variant="primary")
                        yield Static("", id="source-status")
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
                    yield Button("Process selected locally", id="run-queue", variant="primary")
                    yield Button("Retry selected failed", id="retry-selected")
                    yield Button("Remove selected", id="remove-selected")
                    yield Button("Clear completed", id="clear-done")
                yield Static("", id="queue-status")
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
                    yield Button("Prepare submission", id="prepare-submission", variant="primary")
                    yield Button("Validate selected bundle", id="validate-submission")
                    yield Button("Open pull request", id="open-pr")
                with Horizontal(classes="buttons", id="maintainer-actions"):
                    yield Button("Publish selected (verify + clean)", id="publish-selected", variant="warning")
                    yield Button("Rebuild index", id="rebuild")
                    yield Button("Commit staging", id="commit-staging")
                    yield Button("Promote staging → main", id="promote-main", variant="error")
                yield Static("", id="submission-status")
                yield Log(id="submission-log")

            with TabPane("Library", id="tab-library"):
                with Horizontal(classes="query-row"):
                    yield Input(placeholder="Search library title/author/file", id="library-query")
                    yield Button("Search", id="library-search", variant="primary")
                    yield Button("Rebuild index", id="library-rebuild")
                yield DataTable(id="library-table")
                with Horizontal(classes="buttons"):
                    yield Input(placeholder="New group name (for rename)", id="rename-group-input")
                    yield Button("Rename selected group", id="rename-group")
                    yield Button("Renumber selected group", id="renumber-group")
                    yield Button("Delete selected books", id="delete-books", variant="error")
                yield Static("", id="library-status")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#source-table", DataTable).add_columns("", "Title / file", "Author / group", "Suggested base", "Status")
        self.query_one("#queue-table", DataTable).add_columns("", "Status", "Kind / source", "Group / base", "Attempts", "Error")
        self.query_one("#submission-table", DataTable).add_columns("", "Gutenberg", "Bundle folder", "SHA-256", "Valid", "Problems")
        self.query_one("#library-table", DataTable).add_columns("", "Group", "File", "Title", "Author")
        self._apply_role_visibility()
        self.refresh_all()

    # --- role handling ------------------------------------------------------
    def _apply_role_visibility(self) -> None:
        maintainer = self.role == ROLE_MAINTAINER
        self.query_one("#maintainer-actions", Horizontal).display = maintainer
        self.query_one("#add-selected", Button).label = (
            "Add selected to queue" if maintainer else "Prepare submission(s)"
        )
        summary = self.query_one("#repo-summary", Static)
        branch = self._repo_status.get("branch", "?")
        dirty = self._repo_status.get("count", 0)
        summary.update(f"branch: {branch} • dirty files: {dirty} • mode: {self.role}")

    def _set_status(self, widget_id: str, text: str) -> None:
        self.query_one(widget_id, Static).update(text)

    def _set_status_next_refresh(self, widget_id: str, text: str) -> None:
        """Status that survives the asynchronous refresh triggered alongside it."""
        self._status_overrides[widget_id] = text
        self._set_status(widget_id, text)

    def confirm_action(self, message: str, label: str, callback) -> None:
        """Show a confirmation modal; ``callback(bool)`` runs on dismissal."""
        self.push_screen(ConfirmModal(message, label), callback=callback)

    def _maintainer_fn(self, name: str):
        if self.role != ROLE_MAINTAINER:
            self._set_status("#submission-status", "Denied: switch to Maintainer mode for this action (GitHub permissions still apply).")
            return None
        fn = getattr(self.services, name, None)
        if fn is None:
            self._set_status("#submission-status", "Denied: maintainer service is unavailable in this TUI configuration.")
            return None
        return fn

    # --- suggestions ---------------------------------------------------------
    @staticmethod
    def _suggest(title: str, author: str = "") -> str:
        from ..naming import suggest_base_name

        return suggest_base_name(title, author)

    @staticmethod
    def _group(title: str) -> str:
        from ..text_clean import derive_group_name

        return derive_group_name(title)

    # --- refreshing snapshots -------------------------------------------------
    def refresh_all(self) -> None:
        self._refresh_token += 1
        self.refresh_worker(self._refresh_token)

    def _safe(self, func, default):
        try:
            return func() if func is not None else default
        except Exception:
            return default

    @work(thread=True, exclusive=True, group="refresh")
    def refresh_worker(self, token: int) -> None:
        snapshot = {
            "pdfs": self._safe(self.services.list_pdfs, []),
            "files": self._safe(getattr(self.services, "list_import_files", None), []),
            "queue": self._safe(self.services.list_queue, []),
            "submissions": self._safe(getattr(self.services, "list_submissions", None), []),
            "library": self._safe(lambda: self._call_library(""), []),
            "repo": self._safe(getattr(self.services, "repo_status", None), {}),
        }
        self.call_from_thread(self._populate_snapshot, token, snapshot)

    def _call_library(self, query: str):
        fn = getattr(self.services, "list_library", None)
        return fn(query) if fn else []

    def _populate_snapshot(self, token: int, snapshot: dict) -> None:
        if token != self._refresh_token:
            return
        self._pdfs = list(snapshot.get("pdfs") or [])
        self._files = list(snapshot.get("files") or [])
        self._queue_items = list(snapshot.get("queue") or [])
        self._submission_rows = list(snapshot.get("submissions") or [])
        self._library_rows = list(snapshot.get("library") or [])
        self._repo_status = snapshot.get("repo") or {}

        self._rebuild_source_rows()
        self._populate_queue_table()
        self._populate_submission_table()
        self._populate_library_table()
        self._apply_role_visibility()
        self._update_dashboard()
        self._update_inspector()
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
            f"Queue: {counts or 'empty'} • submissions: {len(self._submission_rows)} "
            f"({valid_submissions} valid) • library books: {len(self._library_rows)}\n"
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

        self._source_rows = rows
        valid_keys = {row["key"] for row in rows}
        self._selection &= valid_keys

        table = self.query_one("#source-table", DataTable)
        table.clear(columns=True)
        table.add_columns("", "Title / file", "Author / group", "Suggested base", "Status")
        for row in rows:
            table.add_row(
                "[x]" if row["key"] in self._selection else "[ ]",
                row["title"], row["author"], row["base"], row["status"],
                key=row["key"],
            )
        self._update_action_labels()

    def _update_action_labels(self) -> None:
        count = len(self._selection)
        button = self.query_one("#add-selected", Button)
        button.label = (
            f"Add {count} selected to queue" if self.role == ROLE_MAINTAINER
            else f"Prepare {count} submission(s)"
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
                self._refresh_table_checks("#source-table", self._selection)
                self._update_action_labels()
                self._update_inspector()
        elif table_id == "queue-table":
            item = self._current_queue_item()
            if item:
                self._toggle_key(self._queue_selection, str(item["id"]))
                self._refresh_table_checks("#queue-table", self._queue_selection)
        elif table_id == "submission-table":
            row = self._current_submission_row()
            if row:
                self._toggle_key(self._submission_selection, str(row["path"]))
                self._refresh_table_checks("#submission-table", self._submission_selection)
        elif table_id == "library-table":
            row = self._current_library_row()
            if row:
                self._toggle_key(self._library_selection, str(row["path"]))
                self._refresh_table_checks("#library-table", self._library_selection)

    @staticmethod
    def _toggle_key(keys: set[str], key: str) -> None:
        if key in keys:
            keys.remove(key)
        else:
            keys.add(key)

    def _refresh_table_checks(self, table_id: str, selected: set[str]) -> None:
        table = self.query_one(table_id, DataTable)
        for row_key in list(table.rows):
            key = str(row_key.value)
            try:
                table.update_cell(row_key, 0, "[x]" if key in selected else "[ ]")
            except Exception:
                pass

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

    def on_key(self, event: events.Key) -> None:
        focused = self.focused
        if focused is None or not isinstance(focused, DataTable):
            return
        if event.key == "space":
            self._toggle_current(focused.id or "")
            event.prevent_default()
            event.stop()
        elif event.key == "a":
            self._select_all_current()
        elif event.key == "x":
            self._clear_current_selection()

    def _update_inspector(self) -> None:
        row = self._current_source_row()
        inspector = self.query_one("#inspector", Static)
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
            f"Selected: {selected} item(s)\n\n"
            "Contributor: Gutenberg selections become raw PR submissions.\n"
            "Maintainer: selections are queued for local processing."
        )

    # --- queue table -----------------------------------------------------------
    def _populate_queue_table(self) -> None:
        table = self.query_one("#queue-table", DataTable)
        table.clear(columns=True)
        table.add_columns("", "Status", "Kind / source", "Group / base", "Attempts", "Error")
        self._queue_selection &= {str(i["id"]) for i in self._queue_items}
        for item in self._queue_items:
            table.add_row(
                "[x]" if str(item["id"]) in self._queue_selection else "[ ]",
                item.get("status", "?"),
                f"{item.get('kind', '?')}:{item.get('source', '?')}",
                f"{item.get('group') or ''} / {item.get('base') or ''}".strip(" /"),
                str(item.get("attempts", 0)),
                str(item.get("error") or "")[:60],
                key=str(item["id"]),
            )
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
        table.clear(columns=True)
        table.add_columns("", "Gutenberg", "Bundle folder", "SHA-256", "Valid", "Problems")
        self._submission_selection &= {str(r["path"]) for r in self._submission_rows}
        for row in self._submission_rows:
            problems = row.get("problems") or []
            table.add_row(
                "[x]" if str(row["path"]) in self._submission_selection else "[ ]",
                str(row.get("gutenberg_id", "?")),
                Path(str(row.get("path", ""))).name,
                str(row.get("sha256", "")),
                "yes" if row.get("valid") else "NO",
                "; ".join(problems)[:80],
                key=str(row["path"]),
            )
        self._set_status(
            "#submission-status",
            f"{len(self._submission_rows)} bundle(s) • {len(self._submission_selection)} selected",
        )

    def _current_submission_row(self) -> dict | None:
        table = self.query_one("#submission-table", DataTable)
        if table.row_count == 0:
            return None
        row = min(table.cursor_row, table.row_count - 1)
        return self._submission_rows[row] if row < len(self._submission_rows) else None

    # --- library table ----------------------------------------------------------
    def _populate_library_table(self) -> None:
        table = self.query_one("#library-table", DataTable)
        table.clear(columns=True)
        table.add_columns("", "Group", "File", "Title", "Author")
        self._library_selection &= {str(r["path"]) for r in self._library_rows}
        for row in self._library_rows:
            table.add_row(
                "[x]" if str(row["path"]) in self._library_selection else "[ ]",
                row.get("group", ""),
                row.get("name", ""),
                " ".join(str(row.get("title", "")).split()),
                " ".join(str(row.get("author", "")).split()),
                key=str(row["path"]),
            )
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
                self.refresh_all()
        elif button == "search":
            self._start_search()
        elif button == "select-all":
            self.focus_table("#source-table")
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
        enqueue_many = getattr(self.services, "enqueue_many", None)
        if enqueue_many:
            added = enqueue_many(entries)
        else:
            added = [self.services.enqueue(e["kind"], e["source"], e["group"], e["base"]) for e in entries]
        self._set_status("#source-status", f"Queued {len(added)} item(s). Processing is local only.")
        self.refresh_all()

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
        self._set_status("#queue-status", "Processing selected locally (no commit/push/publish)…")
        self.query_one("#queue-log", Log).write_line("Processing started…")
        self.queue_worker(ids)

    def action_run_queue(self) -> None:
        self.start_queue_worker()

    @work(thread=True, exclusive=True, group="queue")
    def queue_worker(self, ids: list[str] | None) -> None:
        def progress(result):
            self.call_from_thread(self._queue_progress, result)

        try:
            results = _call_adapt(self.services.run_queue, ids=ids, progress=progress)
            error = None
        except Exception as e:
            results, error = [], str(e)
        self.call_from_thread(self._after_queue, list(results or []), error)

    def _queue_progress(self, result) -> None:
        item, path, error = result
        log = self.query_one("#queue-log", Log)
        if error:
            log.write_line(f"FAILED {item.get('kind')}:{item.get('source')} — {error}")
        else:
            log.write_line(f"OK {item.get('kind')}:{item.get('source')} -> {path}")
        self._set_status("#queue-status", f"Last: {item.get('id')} {'failed' if error else 'done'}")

    def _after_queue(self, results: list, error: str | None) -> None:
        if error:
            self._set_status("#queue-status", f"Processing failed: {error}")
            self.query_one("#queue-log", Log).write_line(f"FAILED: {error}")
        else:
            failures = sum(1 for _, _, err in results if err)
            self._set_status(
                "#queue-status",
                f"Processed {len(results)} item(s), {failures} failed. Local only — not indexed/committed.",
            )
        self._status_overrides["#queue-status"] = self.query_one("#queue-status", Static).render().__str__()
        self.refresh_all()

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
        count = self.services.rebuild_index()
        message = f"Wrote {count} book(s) to index.json (local only — not committed)."
        self._set_status("#submission-status", message)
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
            count = fn([Path(p) for p in paths])
            self._library_selection.clear()
            self._set_status_next_refresh("#library-status", f"Deleted {count} book(s) (backed up first).")
            self.refresh_all()

        self.confirm_action(
            f"Delete {len(paths)} selected book(s)? Backups are written first, then the index is rebuilt.",
            "Delete books",
            _after,
        )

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
