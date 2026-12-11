"""TUI service bindings.

The app talks to the rest of the project through this small object so tests
can inject fakes instead of hitting the network or the real library.

``role`` is a UI preference, **not** an authorization boundary: maintainer-only
callables are omitted for contributors, and publish/promote actions still
require confirmation plus the operator's actual git/GitHub permissions.
"""
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


@dataclass
class TuiServices:
    list_pdfs: Callable[[], list[Path]]
    search_books: Callable[..., list[dict]]
    enqueue: Callable[[str, str, str, str], dict]
    list_queue: Callable[[], list[dict]]
    run_queue: Callable[..., list]
    retry_failed: Callable[..., int]
    clear_done: Callable[[], int]
    rebuild_index: Callable[[], int]

    enqueue_many: Callable[[list], list[dict]] | None = None
    remove_queue: Callable[[list], int] | None = None
    list_import_files: Callable[[], list[Path]] | None = None
    list_submissions: Callable[[], list[dict]] | None = None
    validate_submission: Callable[[Path], list[str]] | None = None
    prepare_submission: Callable[..., Path] | None = None
    open_submission_pr: Callable[[Path], str] | None = None
    repo_status: Callable[[], dict] | None = None
    list_library: Callable[[str], list[dict]] | None = None
    delete_books: Callable[[list], int] | None = None
    list_backups: Callable[[], list[dict]] | None = None
    rename_group: Callable[[str, str], str] | None = None
    renumber_group: Callable[[str], int] | None = None
    health_check: Callable[[], list[str]] | None = None
    cache_stats: Callable[[], str] | None = None
    duplicate_index: Callable[[], dict] | None = None
    fetch_origin: Callable[[], None] | None = None

    # Maintainer-only (present only when built for maintainer role).
    publish_submissions: Callable[[list], list[Path]] | None = None
    commit_paths: Callable[..., dict] | None = None
    promote_staging: Callable[[], dict] | None = None
    restore_backups: Callable[[], list[str]] | None = None
    restore_from_git: Callable[[], dict] | None = None


def default_services(role: str = "contributor") -> TuiServices:
    from .. import config, library, queue

    def list_pdfs():
        folder = Path(config.input_folder)
        return sorted(folder.glob("*.pdf")) if folder.exists() else []

    def list_import_files():
        folder = Path(config.input_folder)
        if not folder.exists():
            return []
        return sorted(
            p for p in folder.iterdir()
            if p.is_file() and p.suffix.lower() in {".epub", ".md", ".markdown", ".txt"}
        )

    def search_books(source, query, language=None):
        import gutenberg_scraper as gs

        if source == "gutendex":
            results = gs.search_gutendex(query, language=language)
        else:
            results = gs.search_catalog_offline(query, language=language)
        saved = gs.load_saved_ids()
        for book in results:
            book.setdefault("already_saved", str(book.get("id")) in saved)
        return results

    def enqueue(kind, source, group, base):
        return queue.ImportQueue().add(kind, source, group=group or None, base=base or None)

    def enqueue_many(entries):
        return queue.ImportQueue().add_many(entries)

    def list_queue():
        return queue.ImportQueue().items

    def run_queue(ids=None, progress=None, event=None, cancel_event=None):
        from .. import queue_runner

        return queue_runner.run_pending(
            on_progress=progress, selected_ids=ids, on_event=event, cancel_event=cancel_event,
        )

    def retry_failed(ids=None):
        return queue.ImportQueue().retry_failed(ids)

    def remove_queue(ids):
        return queue.ImportQueue().remove(ids)

    def clear_done():
        return queue.ImportQueue().clear(queue.DONE)

    def rebuild_index():
        return library.rebuild_index()

    def list_submissions():
        from .. import submit, submission_rules

        def catalog_info(gid):
            try:
                import gutenberg_scraper as gs

                info = gs.catalog_lookup_by_id(str(gid))
            except Exception:
                return ""
            return (info or {}).get("title") or ""

        rows = []
        for directory in submit.find_submissions():
            try:
                metadata, raw = submission_rules.load_submission(directory)
                problems = submission_rules.validate_submission_dir(directory)
                gid = str(metadata.get("source_id", "?"))
                rows.append({
                    "path": str(directory),
                    "gutenberg_id": gid,
                    "title": catalog_info(gid) or f"Gutenberg #{gid}",
                    "author": metadata.get("author") or "",
                    "sha256": str(metadata.get("content_sha256", ""))[:12],
                    "bytes": len(raw),
                    "valid": not problems,
                    "problems": problems,
                })
            except Exception as e:
                rows.append({
                    "path": str(directory), "gutenberg_id": "?", "title": directory.name,
                    "sha256": "", "bytes": 0, "valid": False, "problems": [str(e)],
                })
        return rows

    def validate_submission(path):
        from .. import submission_rules

        return submission_rules.validate_submission_dir(Path(path))

    def prepare_submission(gutenberg_id, raw_file=None, note=""):
        from .. import submit

        return submit.prepare_submission(
            gutenberg_id,
            raw_file=Path(raw_file) if raw_file else None,
            note=note or "",
        )

    def open_submission_pr(path):
        from .. import submit

        plan = submit.open_pr(Path(path), confirm=True)
        return plan.existing_pr_url or f"branch {plan.branch} pushed; PR created"

    def repo_status():
        from .. import gitpub

        return gitpub.repo_status(config.DATA_REPO_DIR)

    def list_library(query=""):
        books = library.search_books(query) if query else library.list_books()
        return [
            {
                "path": str(book.path),
                "group": book.group,
                "name": book.path.name,
                "title": book.title,
                "author": book.author,
            }
            for book in books
        ]

    def list_backups():
        root = config.STATE_DIR / "backups"
        if not root.exists():
            return []
        rows = []
        for directory in sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True):
            files = [p for p in directory.rglob("*") if p.is_file()]
            rows.append({"stamp": directory.name, "path": str(directory), "count": len(files)})
        return rows

    def delete_books(paths):
        count = 0
        for path in paths:
            library.delete_book(Path(path))
            count += 1
        if count:
            library.rebuild_index()
        return count

    def rename_group(old, new):
        return str(library.rename_group(old, new))

    def renumber_group(group):
        return len(library.renumber_group(group))

    def health_check():
        from .. import health

        return [
            f"{'[ok]' if c.ok else '[FAIL]' if c.required else '[warn]'} {c.name}: {c.detail}"
            for c in health.run_checks()
        ]

    def cache_stats():
        from .. import cache

        raw = cache.get_raw_cache()
        stats = raw.stats()
        return f"Raw download cache: {stats['count']} book(s), {stats['bytes'] / 1024 ** 2:.1f} MB"

    def _norm(value) -> str:
        import re as _re

        return _re.sub(r"\s+", " ", str(value or "").lower().replace("_", " ").replace("-", " ")).strip()

    def _index_from_books(books) -> dict:
        by_gid, by_rel, titles = {}, {}, []
        for book in books:
            rel = book.get("file") or book.get("path") or ""
            gid = str(book.get("gutenberg_id") or "")
            if gid:
                by_gid[gid] = rel
            if rel:
                by_rel[_norm(rel)] = rel
            title = book.get("book_title") or book.get("title") or Path(rel).stem
            titles.append((_norm(title), str(title), rel))
        return {"by_gid": by_gid, "by_rel": by_rel, "titles": titles}

    def duplicate_index():
        import json as _json
        import subprocess as _subprocess
        import time as _time

        local_books = [
            {
                "file": f"{book.group}/{book.path.name}",
                "title": book.title,
                "gutenberg_id": str(book.meta.get("gutenberg_id") or ""),
            }
            for book in library.list_books()
        ]

        origin_books = []
        origin_sha = ""
        try:
            show = _subprocess.run(
                ["git", "-C", str(config.DATA_REPO_DIR), "show", "origin/main:index.json"],
                capture_output=True, text=True, timeout=30,
            )
            if show.returncode == 0:
                origin_books = _json.loads(show.stdout).get("books", [])
            rev = _subprocess.run(
                ["git", "-C", str(config.DATA_REPO_DIR), "rev-parse", "--short", "origin/main"],
                capture_output=True, text=True, timeout=30,
            )
            origin_sha = rev.stdout.strip() if rev.returncode == 0 else ""
        except Exception:
            pass

        return {
            "checked_at": _time.time(),
            "origin_sha": origin_sha,
            "local": _index_from_books(local_books),
            "origin": _index_from_books(origin_books),
        }

    def fetch_origin():
        import subprocess as _subprocess

        try:
            _subprocess.run(
                ["git", "-C", str(config.DATA_REPO_DIR), "fetch", "origin", "main"],
                capture_output=True, text=True, timeout=60, check=False,
            )
        except Exception:
            pass

    services = TuiServices(
        list_pdfs=list_pdfs,
        search_books=search_books,
        enqueue=enqueue,
        list_queue=list_queue,
        run_queue=run_queue,
        retry_failed=retry_failed,
        clear_done=clear_done,
        rebuild_index=rebuild_index,
        enqueue_many=enqueue_many,
        remove_queue=remove_queue,
        list_import_files=list_import_files,
        list_submissions=list_submissions,
        validate_submission=validate_submission,
        prepare_submission=prepare_submission,
        open_submission_pr=open_submission_pr,
        repo_status=repo_status,
        list_library=list_library,
        delete_books=delete_books,
        list_backups=list_backups,
        rename_group=rename_group,
        renumber_group=renumber_group,
        health_check=health_check,
        cache_stats=cache_stats,
        duplicate_index=duplicate_index,
        fetch_origin=fetch_origin,
    )

    if role == "maintainer":
        def publish_submissions(paths):
            from .. import submit

            targets = []
            for path in paths:
                targets.append(submit.promote_submission(Path(path), verify=True))
            return targets

        def commit_paths(paths, message, push=False):
            from .. import gitpub

            return gitpub.commit_paths(config.DATA_REPO_DIR, paths, message, push=push)

        def promote_staging():
            from .. import gitpub

            return gitpub.promote(config.DATA_REPO_DIR, source="staging", target="main", push=True)

        def restore_backups():
            """Copy backup files that are missing from the library (never overwrites)."""
            root = config.STATE_DIR / "backups"
            restored: list[str] = []
            if not root.exists():
                return restored
            for backup_file in sorted(p for p in root.rglob("*") if p.is_file()):
                parts = backup_file.parts
                if "backups" not in parts:
                    continue
                rel = Path(*parts[parts.index("backups") + 2:])
                if not (config.DATA_REPO_DIR / rel).exists():
                    library.restore_backup(backup_file, config.DATA_REPO_DIR)
                    restored.append(str(rel))
            return restored

        def restore_from_git():
            from .. import gitpub

            return gitpub.restore_worktree(config.DATA_REPO_DIR)

        services.publish_submissions = publish_submissions
        services.commit_paths = commit_paths
        services.promote_staging = promote_staging
        services.restore_backups = restore_backups
        services.restore_from_git = restore_from_git

    return services
