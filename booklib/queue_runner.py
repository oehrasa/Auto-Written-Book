"""Execute pending import-queue items through the normal Gutenberg pipeline."""
from pathlib import Path

from . import queue


def _metadata(info: dict, gid: str) -> dict:
    authors = ", ".join(a.get("name", "?") for a in info.get("authors", [])) or None
    return {
        "source": "gutenberg",
        "gutenberg_id": gid,
        "title": info.get("title"),
        "author": authors,
    }


def process_item(item: dict) -> Path:
    """Download and store one queued Gutenberg item, returning the written path."""
    import gutenberg_scraper as gs

    gid = str(item["source"])
    info = gs.catalog_lookup_by_id(gid)
    if not info:
        from Backfill_gutenberg_metadata import fetch_by_gutendex_id

        info = fetch_by_gutendex_id(gid)
    if not info:
        raise RuntimeError(f"could not look up Gutenberg #{gid}")

    title = info.get("title") or "?"
    author = ", ".join(a.get("name", "?") for a in info.get("authors", []))
    group = item.get("group") or gs.conv.derive_group_name(title)
    base = item.get("base") or gs.conv.suggest_base_name(title, author, group)

    raw = gs.download_text_trying_candidates(gs.catalog_url_candidates(gid))
    final = gs.conv.limit_blank_lines(gs.conv.clean_text(raw), max_blank=1)

    output_dir = gs.conv.DATA_REPO_DIR / group
    output_dir.mkdir(parents=True, exist_ok=True)
    volume = gs.conv.next_volume_number(output_dir, base)
    path = output_dir / f"{base} V{volume}P.txt"
    gs.conv.atomic_write_text(path, final)
    gs.conv.write_book_metadata(path, _metadata(info, gid))
    gs.mark_saved(gid)
    return path


def run_pending(limit: int | None = None, on_progress=None) -> list[tuple[dict, Path | None, str | None]]:
    """Process pending items in order. Returns ``(item, written_path, error)`` tuples."""
    import_queue = queue.ImportQueue()
    results: list[tuple[dict, Path | None, str | None]] = []
    processed = 0

    while not limit or processed < limit:
        item = import_queue.next_pending()
        if item is None:
            break
        import_queue.mark(item["id"], queue.RUNNING)
        try:
            path = process_item(item)
        except Exception as e:
            import_queue.mark(item["id"], queue.FAILED, error=str(e))
            results.append((item, None, str(e)))
        else:
            import_queue.mark(item["id"], queue.DONE)
            results.append((item, path, None))
        processed += 1
        if on_progress:
            on_progress(results[-1])

    return results
