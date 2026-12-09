"""Textual app: Import / Gutenberg / Queue / Publish."""
from pathlib import Path

from textual import work
from textual.app import App, ComposeResult
from textual.containers import Horizontal
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Select,
    Static,
    TabbedContent,
    TabPane,
)

from .services import TuiServices, default_services


class BookApp(App):
    CSS_PATH = "app.tcss"
    TITLE = "Auto-Written-Book"
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("ctrl+r", "run_queue", "Run queue"),
    ]

    def __init__(self, services: TuiServices | None = None):
        super().__init__()
        self.services = services or default_services()
        self._pdf_files: list[Path] = []
        self._search_results: list[dict] = []

    # --- layout -------------------------------------------------------------
    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent(initial="tab-import"):
            with TabPane("Import", id="tab-import"):
                yield DataTable(id="pdf-table")
                yield Input(placeholder="Base name (blank = suggestion)", id="pdf-base")
                with Horizontal(classes="buttons"):
                    yield Button("Add to queue", id="add-pdf", variant="primary")
                    yield Button("Refresh", id="refresh-pdfs")
                yield Static("", id="pdf-status")

            with TabPane("Gutenberg", id="tab-search"):
                yield Input(placeholder="Search title/author", id="query")
                yield Select(
                    [("Catalog (offline)", "catalog"), ("Gutendex", "gutendex")],
                    value="catalog",
                    allow_blank=False,
                    id="source",
                )
                with Horizontal(classes="buttons"):
                    yield Button("Search", id="search", variant="primary")
                yield DataTable(id="search-table")
                yield Input(placeholder="Base name (blank = suggestion)", id="search-base")
                yield Button("Add selected to queue", id="add-search")
                yield Static("", id="search-status")

            with TabPane("Queue", id="tab-queue"):
                yield DataTable(id="queue-table")
                with Horizontal(classes="buttons"):
                    yield Button("Run pending", id="run-queue", variant="primary")
                    yield Button("Retry failed", id="retry")
                    yield Button("Clear done", id="clear")
                yield Static("", id="queue-status")

            with TabPane("Publish", id="tab-publish"):
                yield Static("Rebuild index.json from the library on disk.", id="publish-info")
                yield Button("Rebuild index", id="rebuild", variant="primary")
                yield Static("", id="publish-status")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#pdf-table", DataTable).add_columns("File", "Suggested base")
        self.query_one("#search-table", DataTable).add_columns("#", "Title", "Author", "ID")
        self.query_one("#queue-table", DataTable).add_columns("ID", "Status", "Source", "Group", "Base")
        self.refresh_pdfs()
        self.refresh_queue()

    # --- helpers ------------------------------------------------------------
    @staticmethod
    def _suggest(title: str, author: str = "") -> str:
        from ..naming import suggest_base_name

        return suggest_base_name(title, author)

    @staticmethod
    def _group(title: str) -> str:
        from ..text_clean import derive_group_name

        return derive_group_name(title)

    def _selected_row(self, table: DataTable) -> int | None:
        if table.row_count == 0:
            return None
        return min(table.cursor_row, table.row_count - 1)

    # --- data refresh -------------------------------------------------------
    def refresh_pdfs(self) -> None:
        self._pdf_files = list(self.services.list_pdfs())
        table = self.query_one("#pdf-table", DataTable)
        table.clear()
        for path in self._pdf_files:
            table.add_row(path.name, self._suggest(path.stem))
        self.query_one("#pdf-status", Static).update(f"{len(self._pdf_files)} PDF(s) in input folder")

    def refresh_queue(self) -> None:
        items = self.services.list_queue()
        table = self.query_one("#queue-table", DataTable)
        table.clear()
        for item in items:
            table.add_row(
                item["id"],
                item["status"],
                f"{item['kind']}:{item['source']}",
                item.get("group") or "",
                item.get("base") or "",
            )
        self.query_one("#queue-status", Static).update(f"{len(items)} item(s) in queue")

    # --- events -------------------------------------------------------------
    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        table_id = event.data_table.id
        row = event.cursor_row
        if table_id == "pdf-table" and row < len(self._pdf_files):
            self.query_one("#pdf-base", Input).value = self._suggest(self._pdf_files[row].stem)
        elif table_id == "search-table" and row < len(self._search_results):
            book = self._search_results[row]
            author = ", ".join(a.get("name", "?") for a in book.get("authors", []))
            self.query_one("#search-base", Input).value = self._suggest(book.get("title", "?"), author)
        elif table_id == "queue-table":
            self.refresh_queue()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        button = event.button.id
        if button == "refresh-pdfs":
            self.refresh_pdfs()
        elif button == "add-pdf":
            self.add_pdf()
        elif button == "search":
            query = self.query_one("#query", Input).value.strip()
            source = self.query_one("#source", Select).value
            if query:
                self.query_one("#search-status", Static).update(f"Searching {source} for '{query}'...")
                self.search_worker(str(source), query)
        elif button == "add-search":
            self.add_search_result()
        elif button == "run-queue":
            self.action_run_queue()
        elif button == "retry":
            self.query_one("#queue-status", Static).update(f"Reset {self.services.retry_failed()} item(s).")
            self.refresh_queue()
        elif button == "clear":
            self.query_one("#queue-status", Static).update(f"Removed {self.services.clear_done()} item(s).")
            self.refresh_queue()
        elif button == "rebuild":
            count = self.services.rebuild_index()
            self.query_one("#publish-status", Static).update(f"Wrote {count} book(s) to index.json")

    # --- actions ------------------------------------------------------------
    def add_pdf(self) -> None:
        row = self._selected_row(self.query_one("#pdf-table", DataTable))
        if row is None or row >= len(self._pdf_files):
            return
        path = self._pdf_files[row]
        base = self.query_one("#pdf-base", Input).value.strip() or self._suggest(path.stem)
        item = self.services.enqueue("pdf", str(path), self._group(path.stem), base)
        self.query_one("#pdf-status", Static).update(f"Queued {item['id']} ({base})")
        self.refresh_queue()

    def add_search_result(self) -> None:
        row = self._selected_row(self.query_one("#search-table", DataTable))
        if row is None or row >= len(self._search_results):
            return
        book = self._search_results[row]
        title = book.get("title", "?")
        author = ", ".join(a.get("name", "?") for a in book.get("authors", []))
        base = self.query_one("#search-base", Input).value.strip() or self._suggest(title, author)
        item = self.services.enqueue("gutenberg", str(book["id"]), self._group(title), base)
        self.query_one("#search-status", Static).update(f"Queued {item['id']} ({base})")
        self.refresh_queue()

    def action_run_queue(self) -> None:
        self.query_one("#queue-status", Static).update("Running pending items...")
        self.run_queue_worker()

    @work(thread=True, exclusive=True, group="queue")
    def run_queue_worker(self) -> None:
        try:
            results = self.services.run_queue()
            error = None
        except Exception as e:
            results, error = [], str(e)
        self.call_from_thread(self.after_queue_run, results, error)

    def after_queue_run(self, results: list, error: str | None) -> None:
        if error:
            self.query_one("#queue-status", Static).update(f"Queue failed: {error}")
        else:
            self.query_one("#queue-status", Static).update(f"Processed {len(results)} item(s)")
        self.refresh_queue()

    # --- workers ------------------------------------------------------------
    @work(thread=True, exclusive=True, group="search")
    def search_worker(self, source: str, query: str) -> None:
        try:
            results = self.services.search_books(source, query)
            error = None
        except Exception as e:
            results, error = [], str(e)
        self.call_from_thread(self.show_search_results, results, error)

    def show_search_results(self, results: list[dict], error: str | None) -> None:
        self._search_results = results
        table = self.query_one("#search-table", DataTable)
        table.clear()
        for index, book in enumerate(results, start=1):
            author = ", ".join(a.get("name", "?") for a in book.get("authors", []))
            table.add_row(str(index), book.get("title", "?"), author, str(book.get("id", "?")))
        status = f"Error: {error}" if error else f"{len(results)} result(s)"
        self.query_one("#search-status", Static).update(status)
