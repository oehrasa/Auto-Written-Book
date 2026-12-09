"""TUI service bindings.

The app talks to the rest of the project through this small object so tests
can inject fakes instead of hitting the network or the real library.
"""
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


@dataclass
class TuiServices:
    list_pdfs: Callable[[], list[Path]]
    search_books: Callable[[str, str], list[dict]]  # (source, query)
    enqueue: Callable[[str, str, str, str], dict]   # (kind, source, group, base)
    list_queue: Callable[[], list[dict]]
    run_queue: Callable[[], list]
    retry_failed: Callable[[], int]
    clear_done: Callable[[], int]
    rebuild_index: Callable[[], int]


def default_services() -> TuiServices:
    from .. import config, library, queue

    def list_pdfs():
        folder = Path(config.input_folder)
        return sorted(folder.glob("*.pdf")) if folder.exists() else []

    def search_books(source, query):
        import gutenberg_scraper as gs

        if source == "gutendex":
            return gs.search_gutendex(query)
        return gs.search_catalog_offline(query)

    def enqueue(kind, source, group, base):
        return queue.ImportQueue().add(kind, source, group=group or None, base=base or None)

    def list_queue():
        return queue.ImportQueue().items

    def run_queue():
        from .. import queue_runner

        return queue_runner.run_pending()

    def retry_failed():
        return queue.ImportQueue().retry_failed()

    def clear_done():
        return queue.ImportQueue().clear(queue.DONE)

    def rebuild_index():
        return library.rebuild_index()

    return TuiServices(
        list_pdfs=list_pdfs,
        search_books=search_books,
        enqueue=enqueue,
        list_queue=list_queue,
        run_queue=run_queue,
        retry_failed=retry_failed,
        clear_done=clear_done,
        rebuild_index=rebuild_index,
    )
