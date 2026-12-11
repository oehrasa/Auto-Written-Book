#!/usr/bin/env python3
"""Umbrella CLI for Auto-Written-Book.

The original entry points (pdfcon.py, gutenberg_scraper.py,
Backfill_gutenberg_metadata.py) still work; this just gives them one front
door alongside the library/queue/health tools.
"""
import argparse
import os
import sys
from pathlib import Path


# --- commands ---------------------------------------------------------------
def cmd_pdf(args):
    import pdfcon

    pdfcon.main()


def cmd_gutenberg(args):
    import gutenberg_scraper as gs

    gs.run(gs.parse_args(args.rest))


def cmd_backfill(args):
    import Backfill_gutenberg_metadata as backfill

    backfill.run()


def cmd_import(args):
    from booklib import config, dedupe, formats, library, manifest, notify
    from booklib.naming import suggest_base_name
    from booklib.text_clean import derive_group_name

    path = Path(args.path)
    if not path.exists():
        print(f"Not found: {path}")
        return 1

    text = formats.import_text(path)
    report = dedupe.duplicate_report(text, path.stem, config.DATA_REPO_DIR)
    if not args.force:
        if report["exact"]:
            print(f"Already in the library: {report['exact'][0]} (use --force to add anyway)")
            return 1
        if report["similar"]:
            score, match = report["similar"][0]
            print(f"Similar book exists: {match} (match {score:.2f}; use --force to add anyway)")
            return 1

    group = args.group or derive_group_name(path.stem)
    base = args.base or suggest_base_name(path.stem)
    output_dir = config.DATA_REPO_DIR / group
    output_dir.mkdir(parents=True, exist_ok=True)
    volume = manifest.next_volume_number(output_dir, base)
    target = output_dir / f"{base} V{volume}P.txt"

    manifest.atomic_write_text(target, text)
    manifest.write_book_metadata(target, {
        "source": "file",
        "title": path.stem,
        "content_sha256": report["content_sha256"],
    })
    count = library.rebuild_index()
    print(f"Imported {target} ({count} books in index.json)")
    notify.notify("Auto-Written-Book", f"Imported {target.name}")
    return 0


def cmd_health(args):
    from booklib import health

    checks = health.run_checks(network=args.network)
    health.print_checks(checks)
    return health.exit_code(checks)


def cmd_config(args):
    import json

    from booklib import config, settings

    if args.action == "path":
        print(settings.user_config_path())
    elif args.action == "init":
        path = settings.write_default_config(Path(args.output) if args.output else settings.user_config_path())
        print(f"Wrote {path}")
    elif args.action == "show":
        print(json.dumps(config.CONFIG, indent=2, default=str))


def cmd_library(args):
    from booklib import config, library

    repo = config.DATA_REPO_DIR
    if args.action == "list":
        for book in library.list_books(repo):
            print(f"{book.group}/{book.path.name}\t{book.title}\t{book.author}")
    elif args.action == "search":
        for book in library.search_books(args.query, repo):
            print(f"{book.group}/{book.path.name}\t{book.title}\t{book.author}")
    elif args.action == "delete":
        path = Path(args.path)
        if not path.is_absolute():
            path = repo / path
        if not args.yes:
            answer = input(f"Delete {path}? [y/N] ").strip().lower()
            if answer != "y":
                print("Cancelled.")
                return 0
        backups = library.delete_book(path, repo, backup=not args.no_backup)
        print(f"Deleted {path}")
        for backup in backups:
            print(f"  backup: {backup}")
    elif args.action == "rename-group":
        print(f"Renamed to {library.rename_group(args.old, args.new, repo)}")
    elif args.action == "renumber":
        for _, final in library.renumber_group(args.group, repo):
            print(f"  -> {final.name}")
    elif args.action == "rebuild-index":
        count = library.rebuild_index(repo)
        print(f"Wrote {count} book(s) to index.json")
    return 0


def cmd_queue(args):
    from booklib import queue

    import_queue = queue.ImportQueue()
    if args.action == "add":
        item = import_queue.add(args.kind, args.source, group=args.group, base=args.base)
        print(f"{item['id']}  {item['status']}  {item['kind']}:{item['source']}")
    elif args.action == "list":
        for item in import_queue.items:
            print(f"{item['id']}  {item['status']:<8} {item['kind']}:{item['source']}  {item.get('error') or ''}")
    elif args.action == "run":
        from booklib import queue_runner

        if not import_queue.by_status(queue.PENDING):
            print("Queue is empty.")
            return 0
        for item, path, error in queue_runner.run_pending(limit=args.limit):
            print(f"{'ok  ' if path else 'fail'} {item['kind']}:{item['source']}  {path or error}")
        from booklib import notify

        notify.notify("Auto-Written-Book", "Queue run finished")
    elif args.action == "retry":
        print(f"Reset {import_queue.retry_failed()} failed item(s) to pending.")
    elif args.action == "clear":
        print(f"Removed {import_queue.clear(queue.DONE)} completed item(s).")
    return 0


def cmd_submit(args):
    import shlex

    from booklib import submit

    ids = args.gutenberg_id or []
    if args.file and len(ids) != 1:
        print("--file can only be used with exactly one --gutenberg-id.")
        return 2

    failures = 0
    for gid in ids:
        try:
            directory = submit.prepare_submission(
                gid,
                raw_file=Path(args.file) if args.file else None,
                note=args.note or "",
            )
        except Exception as e:
            print(f"FAILED #{gid}: {e}")
            failures += 1
            continue

        print(f"Wrote validated submission: {directory}")
        try:
            plan = submit.open_pr(directory, confirm=args.pr)
        except submit.SubmissionError as e:
            print(f"Could not open the PR for #{gid}: {e}")
            failures += 1
            continue

        if args.pr:
            if plan.existing_pr_url:
                print(f"PR already open: {plan.existing_pr_url}")
            else:
                print("Opened PR.")
        else:
            print("\nNext steps (rerun with --pr to run them):")
            for command in plan.commands:
                print("  " + " ".join(shlex.quote(part) for part in command))
    return 1 if failures else 0


def cmd_publish(args):
    from booklib import config, gitpub, library, manifest, notify, submit

    directories = [Path(args.path)] if args.path else submit.find_submissions()
    if not directories:
        print("No submissions found.")
        return 0

    published = 0
    targets = []
    consumed = []
    for directory in directories:
        problems = submit.submission_rules.validate_submission_dir(directory)
        if problems:
            print(f"SKIP {directory}: {'; '.join(problems)}")
            continue
        if args.dry_run:
            print(f"Would publish {directory}")
            continue
        if not args.yes:
            answer = input(f"Publish {directory.name}? [y/N] ").strip().lower()
            if answer != "y":
                print("Skipped.")
                continue
        try:
            target = submit.promote_submission(
                directory,
                verify=not args.no_verify,
                keep_staging=args.keep_staging,
            )
        except Exception as e:
            print(f"FAILED {directory}: {e}")
            continue
        print(f"Published {target}")
        targets.append(target)
        if not args.keep_staging:
            consumed.append(directory)
        published += 1

    if published:
        count = library.rebuild_index()
        print(f"index.json now has {count} book(s).")
        notify.notify("Auto-Written-Book", f"Published {published} submission(s)")

        if args.commit or args.push:
            ids = [manifest.read_book_metadata(t).get("gutenberg_id") for t in targets]
            label = ", ".join(f"#{gid}" for gid in ids if gid) or f"{published} book(s)"
            paths = [config.MANIFEST_PATH] + sorted({t.parent for t in targets}) + consumed
            result = gitpub.commit_paths(config.DATA_REPO_DIR, paths, f"Publish {label}", push=args.push)
            state = "Committed" if result["committed"] else "Nothing to commit"
            print(f"{state} on {result['branch']}" + (" and pushed." if result["pushed"] else "."))
    return 0


def cmd_promote(args):
    from booklib import config, gitpub

    if not args.yes:
        answer = input(
            f"Merge origin/{args.source} into {args.target} in {config.DATA_REPO_DIR} and push? [y/N] "
        ).strip().lower()
        if answer != "y":
            print("Cancelled.")
            return 0
    try:
        result = gitpub.promote(
            config.DATA_REPO_DIR,
            source=args.source,
            target=args.target,
            push=not args.no_push,
            allow_dirty=args.allow_dirty,
        )
    except Exception as e:
        print(f"Promote failed: {e}")
        return 1
    print(f"Merged {result['merged']}" + (" and pushed." if result["pushed"] else "."))
    return 0


def cmd_cache(args):
    from booklib import cache

    raw = cache.get_raw_cache()
    if args.action == "stats":
        stats = raw.stats()
        print(f"{stats['count']} book(s), {stats['bytes'] / 1024 ** 2:.1f} MB on disk")
    elif args.action == "list":
        for entry in raw.entries():
            print(
                f"#{entry.get('gutenberg_id', '?'):>7}  {entry.get('chars', 0):>9,} chars  "
                f"{entry.get('bytes', 0) / 1024:>7.0f} KiB  {entry.get('url', '')}"
            )
    elif args.action == "clear":
        print(f"Removed {raw.clear()} cached book(s).")
    elif args.action == "prune":
        print(f"Pruned {raw.prune()} cached book(s).")
    return 0


def cmd_tui(args):
    from booklib.tui.app import BookApp

    role = getattr(args, "role", "contributor") or "contributor"
    if role == "maintainer":
        print(
            "Maintainer mode is a UI preference only. Publish/promote still require "
            "your local credentials and confirmation; they grant no extra GitHub rights."
        )
    BookApp(role=role).run()


# --- parser -----------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="awb", description="Auto-Written-Book tools.")
    parser.add_argument("--config", help="path to config.toml (overrides the default locations)")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("pdf", help="convert PDFs from input_folder").set_defaults(func=cmd_pdf)

    p = sub.add_parser("gutenberg", help="search/download Project Gutenberg")
    p.add_argument("rest", nargs=argparse.REMAINDER, help="options passed to gutenberg_scraper.py")
    p.set_defaults(func=cmd_gutenberg)

    sub.add_parser("backfill", help="backfill metadata for old Gutenberg imports").set_defaults(func=cmd_backfill)

    p = sub.add_parser("import", help="import EPUB/Markdown/TXT into the library")
    p.add_argument("path")
    p.add_argument("--group")
    p.add_argument("--base")
    p.add_argument("--force", action="store_true", help="add even if a duplicate looks likely")
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("health", help="check the environment")
    p.add_argument("--network", action="store_true", help="also test mirror connectivity")
    p.set_defaults(func=cmd_health)

    p = sub.add_parser("config", help="inspect or create configuration")
    config_sub = p.add_subparsers(dest="action", required=True)
    config_sub.add_parser("path", help="print the user config path")
    init = config_sub.add_parser("init", help="write a commented default config")
    init.add_argument("--output", help="where to write it (default: user config path)")
    config_sub.add_parser("show", help="print the merged configuration")
    p.set_defaults(func=cmd_config)

    p = sub.add_parser("library", help="manage the published library")
    lib = p.add_subparsers(dest="action", required=True)
    lib.add_parser("list")
    search = lib.add_parser("search")
    search.add_argument("query")
    delete = lib.add_parser("delete")
    delete.add_argument("path")
    delete.add_argument("--yes", action="store_true")
    delete.add_argument("--no-backup", action="store_true")
    rename = lib.add_parser("rename-group")
    rename.add_argument("old")
    rename.add_argument("new")
    renumber = lib.add_parser("renumber")
    renumber.add_argument("group")
    lib.add_parser("rebuild-index")
    p.set_defaults(func=cmd_library)

    p = sub.add_parser("queue", help="persistent import queue")
    q = p.add_subparsers(dest="action", required=True)
    add = q.add_parser("add")
    add.add_argument("kind", choices=["gutenberg", "pdf"])
    add.add_argument("source")
    add.add_argument("--group")
    add.add_argument("--base")
    q.add_parser("list")
    q.add_parser("run")
    q.add_parser("retry")
    q.add_parser("clear")
    p.set_defaults(func=cmd_queue)

    p = sub.add_parser("cache", help="inspect/clear cached Gutenberg downloads")
    cache_sub = p.add_subparsers(dest="action", required=True)
    for action in ("stats", "list", "prune", "clear"):
        cache_sub.add_parser(action)
    p.set_defaults(func=cmd_cache)

    p = sub.add_parser("tui", help="interactive terminal UI")
    p.add_argument("--role", choices=["contributor", "maintainer"], default="contributor",
                   help="UI role (not authorization; GitHub permissions still apply)")
    p.set_defaults(func=cmd_tui)

    p = sub.add_parser("submit", help="prepare a Gutenberg submission for Ashurbanipal")
    p.add_argument("--gutenberg-id", action="append", required=True, help="repeatable for a batch")
    p.add_argument("--file", help="use this raw text file instead of downloading (single ID only)")
    p.add_argument("--note")
    p.add_argument("--pr", action="store_true", help="create the branch/commit/push/PR (otherwise print commands)")
    p.set_defaults(func=cmd_submit)

    p = sub.add_parser("publish", help="promote validated submissions into the library")
    p.add_argument("--path", help="one submission folder (default: all under submissions/)")
    p.add_argument("--yes", action="store_true", help="don't ask for confirmation")
    p.add_argument("--no-verify", action="store_true", help="skip the Gutenberg provenance comparison")
    p.add_argument("--keep-staging", action="store_true", help="don't delete the submission folder after publishing")
    p.add_argument("--dry-run", action="store_true", help="validate only, write nothing")
    p.add_argument("--commit", action="store_true", help="commit the published files and index.json")
    p.add_argument("--push", action="store_true", help="commit and push the current branch")
    p.set_defaults(func=cmd_publish)

    p = sub.add_parser("promote", help="merge staging into main and push")
    p.add_argument("--source", default="staging")
    p.add_argument("--target", default="main")
    p.add_argument("--no-push", action="store_true")
    p.add_argument("--allow-dirty", action="store_true")
    p.add_argument("--yes", action="store_true", help="don't ask for confirmation")
    p.set_defaults(func=cmd_promote)

    return parser


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    args, extra = build_parser().parse_known_args(argv)
    # `awb gutenberg --query x` : argparse's REMAINDER doesn't capture a
    # leading option, so forward whatever it left over to the scraper.
    if extra:
        if hasattr(args, "rest"):
            args.rest = extra + args.rest
        else:
            build_parser().error(f"unrecognized arguments: {' '.join(extra)}")
    if args.config:
        # booklib reads this at import time; commands import lazily.
        os.environ["AWB_CONFIG"] = args.config
    result = args.func(args)
    return int(result or 0)


if __name__ == "__main__":
    sys.exit(main())
