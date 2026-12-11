"""Execute pending import-queue items through the normal local pipeline.

Processing means only: obtain text, clean it, validate it lightly, and write a
local ``Group/Base VnP.txt`` plus sidecar. It does **not** rebuild the index,
commit, push, open a PR, or promote branches; those are separate explicit steps.
"""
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


def _write_book(item: dict, final_text: str, metadata: dict, title: str, author: str = "") -> Path:
    from . import manifest
    from .dedupe import text_hash
    from .naming import suggest_base_name
    from .text_clean import derive_group_name

    group = item.get("group") or derive_group_name(title)
    base = item.get("base") or suggest_base_name(title, author, group)

    import pdfcon as conv

    output_dir = conv.DATA_REPO_DIR / group
    output_dir.mkdir(parents=True, exist_ok=True)
    volume = manifest.next_volume_number(output_dir, base)
    path = output_dir / f"{base} V{volume}P.txt"
    manifest.atomic_write_text(path, final_text)
    metadata = {**metadata, "content_sha256": text_hash(final_text)}
    manifest.write_book_metadata(path, metadata)
    return path


def _clean(raw: str) -> str:
    from .text_clean import clean_text, limit_blank_lines

    return limit_blank_lines(clean_text(raw), max_blank=1)


def _process_gutenberg(item: dict) -> Path:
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
    raw = gs.download_text_trying_candidates(gs.catalog_url_candidates(gid), show_progress=False)
    path = _write_book(item, _clean(raw), _metadata(info, gid), title, author)
    gs.mark_saved(gid)
    return path


def _process_pdf(item: dict) -> Path:
    import pdfcon as conv
    from .pdfmeta import read_pdf_metadata

    source = Path(item["source"])
    if not source.exists():
        raise FileNotFoundError(source)
    metadata = read_pdf_metadata(source)
    title = metadata.get("title") or source.stem
    author = metadata.get("author") or ""
    previous_quiet = conv.QUIET
    conv.QUIET = True
    try:
        raw = conv.pdf_to_text(source)
    finally:
        conv.QUIET = previous_quiet
    if not raw.strip():
        raise RuntimeError(f"no text could be extracted from {source.name}")
    return _write_book(
        item,
        _clean(raw),
        {"source": "pdf", "title": title, "author": author or None, "source_file": source.name},
        title,
        author,
    )


def _process_file(item: dict) -> Path:
    from .formats import import_text

    source = Path(item["source"])
    if not source.exists():
        raise FileNotFoundError(source)
    raw = import_text(source)
    if not raw.strip():
        raise RuntimeError(f"no text could be imported from {source.name}")
    return _write_book(
        item,
        _clean(raw),
        {"source": "file", "title": source.stem, "source_file": source.name},
        source.stem,
    )


def process_item(item: dict) -> Path:
    """Process one queued item locally (never commits or publishes)."""
    kind = str(item.get("kind") or "").lower()
    if not kind and str(item.get("source", "")).isdigit():
        kind = "gutenberg"  # legacy queue entries predate explicit kinds
    if kind == "gutenberg":
        return _process_gutenberg(item)
    if kind == "pdf":
        return _process_pdf(item)
    if kind in ("file", "epub", "markdown", "txt"):
        return _process_file(item)
    raise ValueError(f"unsupported queue kind: {kind or item.get('kind')!r}")


def run_pending(limit: int | None = None, on_progress=None, selected_ids=None) -> list[tuple[dict, Path | None, str | None]]:
    """Process selected pending items in queue order.

    ``on_progress`` receives ``(item, written_path, error)`` after each item.
    """
    import_queue = queue.ImportQueue()
    results: list[tuple[dict, Path | None, str | None]] = []
    processed = 0

    while not limit or processed < limit:
        item = import_queue.next_pending(selected_ids)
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
