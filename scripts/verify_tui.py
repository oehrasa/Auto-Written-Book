#!/usr/bin/env python3
"""Verify TUI layout/interactions at several terminal sizes.

    python scripts/verify_tui.py
    python scripts/verify_tui.py --sizes 80x24,140x50 --roles contributor,maintainer
    python scripts/verify_tui.py --out /tmp/opencode/tui-report

Exits non-zero when a visible control in the active pane is clipped, overlaps
another control, falls outside the viewport, or when focus/hints are missing.
Uses fake services only; it never touches the real library or network.
"""
import argparse
import asyncio
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from textual.widgets import Button, DataTable, Input, Select, TabbedContent, TabPane  # noqa: E402

from booklib.tui.app import BookApp  # noqa: E402
from booklib.tui.services import TuiServices  # noqa: E402

PANES = ("tab-home", "tab-add", "tab-queue", "tab-submissions", "tab-library")


def fake_services() -> TuiServices:
    queued = [{
        "id": "q1", "status": "pending", "kind": "gutenberg", "source": "158",
        "group": "Classics", "base": "Emma", "attempts": 0, "error": None,
    }]
    return TuiServices(
        list_pdfs=lambda: [Path("Alpha.pdf"), Path("Beta.pdf"), Path("A very long light novel title volume twelve.pdf")],
        list_import_files=lambda: [Path("Notes.md")],
        search_books=lambda source, query, language=None: [
            {"id": "158", "title": "Emma", "authors": [{"name": "Austen, Jane"}], "already_saved": False}
        ],
        enqueue=lambda kind, source, group, base: {"id": "q2", "status": "pending", "kind": kind, "source": source, "group": group, "base": base},
        enqueue_many=lambda entries: list(entries),
        list_queue=lambda: list(queued),
        run_queue=lambda ids=None, progress=None, event=None, cancel_event=None: [],
        retry_failed=lambda ids=None: 0,
        remove_queue=lambda ids: 0,
        clear_done=lambda: 0,
        rebuild_index=lambda: 1,
        list_submissions=lambda: [{
            "path": "bundle-158", "gutenberg_id": "158", "title": "Emma",
            "sha256": "abcdef012345", "valid": True, "problems": [],
        }],
        validate_submission=lambda path: [],
        prepare_submission=lambda gid, raw_file=None, note="": Path("bundle"),
        open_submission_pr=lambda path: "https://example.invalid/pr/1",
        repo_status=lambda: {"branch": "staging", "dirty": False, "changed": [], "count": 0},
        list_library=lambda query="": [{
            "path": "/library/Classics/Emma V1P.txt", "group": "Classics",
            "name": "Emma V1P.txt", "title": "Emma", "author": "Austen, Jane",
        }],
        delete_books=lambda paths: len(paths),
        rename_group=lambda old, new: new,
        renumber_group=lambda group: 1,
        health_check=lambda: ["[ok] python"],
        cache_stats=lambda: "cache: 0",
        publish_submissions=lambda paths: [Path("Emma V1P.txt")],
        commit_paths=lambda paths, message, push=False: {"committed": True, "pushed": True, "branch": "staging"},
        promote_staging=lambda: {"merged": "origin/staging -> main", "pushed": True},
    )


def overlaps(a, b) -> bool:
    return a.x < b.right and b.x < a.right and a.y < b.bottom and b.y < a.bottom


async def verify_case(size: tuple[int, int], role: str, out_dir: Path | None) -> list[str]:
    width, height = size
    issues: list[str] = []
    app = BookApp(services=fake_services(), role=role)
    async with app.run_test(size=size) as pilot:
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()

        tabs = app.query_one(TabbedContent)
        for pane_id in PANES:
            tabs.active = pane_id
            await pilot.pause()
            pane = app.query_one(f"#{pane_id}", TabPane)

            # Focus should land on the pane's main table (except Home).
            if pane_id != "tab-home":
                tables = list(pane.query(DataTable))
                if tables and app.focused is not tables[0]:
                    issues.append(f"{pane_id}: focus is {app.focused!r}, expected first table")

            buttons = [b for b in pane.query(Button) if b.display and b.region.width > 0]
            for button in buttons:
                label = str(button.label)
                region = button.region
                if region.x < 0 or region.y < 0 or region.right > width or region.bottom > height:
                    issues.append(f"{pane_id} #{button.id}: outside viewport region={region} label={label!r}")
                # Border/padding need roughly two cells on each side.
                if region.width < len(label) + 2:
                    issues.append(f"{pane_id} #{button.id}: clipped label {label!r} width={region.width} needed>={len(label) + 2}")
            for i, left in enumerate(buttons):
                for right in buttons[i + 1:]:
                    if overlaps(left.region, right.region):
                        issues.append(f"{pane_id}: buttons #{left.id} and #{right.id} overlap")

            # Inputs/selects in the active pane must also remain on-screen.
            for widget in list(pane.query(Input)) + list(pane.query(Select)):
                if not widget.display:
                    continue
                region = widget.region
                if region.width > 0 and (region.right > width or region.bottom > height):
                    issues.append(f"{pane_id} #{widget.id}: control outside viewport region={region}")

            # Control hints must be visible on interactive panes.
            if pane_id in ("tab-add", "tab-queue", "tab-library"):
                hints = " ".join(str(w.render()) for w in pane.query(".controls"))
                if "Space" not in hints or "A select" not in hints:
                    issues.append(f"{pane_id}: missing Space/A/X control hints (got {hints!r})")

            if out_dir:
                out_dir.mkdir(parents=True, exist_ok=True)
                (out_dir / f"{role}-{width}x{height}-{pane_id}.svg").write_text(
                    app.export_screenshot(), encoding="utf-8",
                )
    return [f"[{role} {width}x{height}] {issue}" for issue in issues]



async def _until(predicate, pilot, timeout_s: float = 3.0) -> bool:
    deadline = time.perf_counter() + timeout_s
    while time.perf_counter() < deadline:
        if predicate():
            return True
        await pilot.pause(0.01)
    return predicate()


async def profile_case(size: tuple[int, int], role: str, use_real: bool = False) -> dict[str, float]:
    """Measure interaction hot paths. Pilot timings include harness sync, so
    treat them as comparative (before/after), not absolute terminal latency."""
    if use_real:
        from booklib.tui.services import default_services

        services = default_services(role)
    else:
        services = fake_services()
    timings: dict[str, float] = {}
    app = BookApp(services=services, role=role)
    started = time.perf_counter()
    async with app.run_test(size=size) as pilot:
        await pilot.pause(0.01)
        await app.workers.wait_for_complete()
        await pilot.pause(0.01)
        timings["ready_ms"] = (time.perf_counter() - started) * 1000

        tabs = app.query_one(TabbedContent)
        for pane_id in PANES:
            t0 = time.perf_counter()
            tabs.active = pane_id
            await _until(lambda: app.focused is not None and getattr(app.focused, "id", None) in {
                "source-table", "queue-table", "submission-table", "library-table",
            } or pane_id == "tab-home", pilot)
            timings[f"activate_{pane_id}_ms"] = (time.perf_counter() - t0) * 1000

        tabs.active = "tab-add"
        await pilot.pause(0.01)
        table = app.query_one("#source-table", DataTable)
        table.focus()
        await pilot.pause(0.01)

        t0 = time.perf_counter()
        await pilot.press("down")
        timings["cursor_down_press_ms"] = (time.perf_counter() - t0) * 1000

        before = len(app._selection)
        t0 = time.perf_counter()
        await pilot.press("space")
        await _until(lambda: len(app._selection) != before, pilot)
        timings["toggle_space_ms"] = (time.perf_counter() - t0) * 1000

        before = len(app._selection)
        button = app.query_one("#select-all", Button)
        t0 = time.perf_counter()
        button.press()
        await _until(lambda: len(app._selection) == len(app._source_rows), pilot)
        timings["select_all_press_ms"] = (time.perf_counter() - t0) * 1000
        timings["select_all_changed"] = float(len(app._selection) != before)

        app._selection.clear()
        t0 = time.perf_counter()
        await pilot.click("#select-all")
        await _until(lambda: len(app._selection) == len(app._source_rows), pilot)
        timings["select_all_click_ms"] = (time.perf_counter() - t0) * 1000

        # Checkbox must remain in the first column after selection/focus.
        try:
            first_cell = str(table.get_row(app._source_rows[0]["key"])[0]) if app._source_rows else ""
        except Exception:
            first_cell = ""
        timings["checkbox_visible_ms"] = 1.0 if first_cell == "[x]" else 0.0

        t0 = time.perf_counter()
        app.refresh_all()
        await app.workers.wait_for_complete()
        await pilot.pause(0.01)
        timings["refresh_all_ms"] = (time.perf_counter() - t0) * 1000
    return timings


async def run_all(sizes, roles, out_dir) -> list[str]:
    issues: list[str] = []
    for role in roles:
        for size in sizes:
            found = await verify_case(size, role, out_dir)
            status = "FAIL" if found else "PASS"
            print(f"{status} role={role} size={size[0]}x{size[1]}")
            issues.extend(found)
    return issues


def parse_sizes(value: str) -> list[tuple[int, int]]:
    sizes = []
    for part in value.split(","):
        match = re.fullmatch(r"(\d+)x(\d+)", part.strip())
        if not match:
            raise argparse.ArgumentTypeError(f"invalid size {part!r} (expected WIDTHxHEIGHT)")
        sizes.append((int(match.group(1)), int(match.group(2))))
    return sizes


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Verify TUI layout at multiple terminal sizes.")
    parser.add_argument("--sizes", type=parse_sizes, default=[(80, 24), (100, 30), (140, 50)])
    parser.add_argument("--roles", default="contributor,maintainer")
    parser.add_argument("--out", help="directory for screenshot SVGs")
    parser.add_argument("--profile", action="store_true", help="also print interaction timings")
    parser.add_argument("--profile-only", action="store_true", help="only run profiling (skip layout checks)")
    parser.add_argument("--real", action="store_true", help="profile with real services (read-only snapshots)")
    args = parser.parse_args(argv)

    roles = [role.strip() for role in args.roles.split(",") if role.strip()]
    if args.profile or args.profile_only:
        async def _run_profile():
            for role in roles:
                for size in args.sizes:
                    timings = await profile_case(size, role, use_real=args.real)
                    rendered = " ".join(f"{k}={v:.0f}ms" if k.endswith("_ms") else f"{k}={v:.0f}" for k, v in timings.items())
                    print(f"PROFILE role={role} size={size[0]}x{size[1]} {rendered}")
        asyncio.run(_run_profile())
        if args.profile_only:
            return 0
    issues = asyncio.run(run_all(args.sizes, roles, Path(args.out) if args.out else None))
    print(f"\n{len(issues)} issue(s)")
    for issue in issues:
        print(f"  - {issue}")
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
