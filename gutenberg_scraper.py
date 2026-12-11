#!/usr/bin/env python3
"""
Fetches public-domain novels/literature from Project Gutenberg and feeds
them through the exact same cleaning + manifest + publish pipeline as
pdf_to_txt_converter.py.

Search has two layers, tried in order:
1. Gutendex (https://gutendex.com) | fast, hands back exact download URLs,
   but is a free community-run service with no uptime guarantee (observed
   error rates are high; treat it as best-effort).
2. Project Gutenberg's own official offline catalog
   (cache/epub/feeds/pg_catalog.csv.gz) | Gutenberg's own docs recommend
   this for automation instead of hitting their site/search directly.
   Downloaded once, cached locally, refreshed weekly. Used automatically
   if Gutendex fails.

Either way, everything returned is genuinely public domain | both sources
only ever surface Project Gutenberg's own catalog, so there's no per-book
copyright judgment call to make here, unlike a general-purpose scraper.

Two compliance details this script handles automatically:
1. Gutenberg's Terms of Use ask that automated tools use a MIRROR, not
   www.gutenberg.org directly (that site is "for human users only" and
   can auto-block scripted access). All downloads route through
   MIRROR_HOST, falling back to the main site (with a warning) only if
   the mirror request fails.
2. Their license only frees a book's text from all PG restrictions once
   BOTH the header/footer boilerplate AND every reference to the name
   "Project Gutenberg" are gone. clean_text() strips the standard banner;
   find_leftover_gutenberg_mentions() (shared with pdf_to_txt_converter.py)
   double-checks nothing else survived before this writes/publishes.

Every outbound request (the offline-catalog download and every book
download attempt, mirror or fallback) goes through _get() /
_get_with_retries(), which always attaches REQUEST_HEADERS there's a
single choke point for the User-Agent rather than a header set ad hoc per
call, so nothing here can accidentally go out with the bare urllib default.

Gutendex specifically is the one exception: it's fronted by Cloudflare, and
testing showed Python's urllib reliably gets its response body silently
withheld until the socket read times out, on the exact same URL where curl
(same machine, same network, any User-Agent) gets a clean 200 in well
under a second. That's the signature of Cloudflare fingerprinting the TLS
handshake itself rather than any header - Python's default TLS client
looks distinct from curl's/a browser's, and gets tarpitted instead of
outright rejected. Since curl demonstrably gets through, search_gutendex()
shells out to curl instead of trying to out-fingerprint Cloudflare in pure
Python. Everything else (mirror downloads, the offline catalog) isn't
behind that same wall and keeps using urllib via _get()/_get_with_retries().

This script must live in the SAME folder as pdfcon.py (imported below as
`conv`) as it reuses clean_text(), limit_blank_lines(),
find_leftover_gutenberg_mentions(), build_manifest(), write_manifest(),
publish_to_github(), derive_group_name(), and the shared DATA_REPO_DIR /
console / rainbow setup, so the two scripts never drift out of sync on
cleaning rules, manifest format, or group-naming logic.
"""
import argparse
import csv
import gzip
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
import urllib.error
import urllib.request
import urllib.parse
from pathlib import Path

import pdfcon as conv
from booklib import cache
from rich.progress import BarColumn, DownloadColumn, Progress, TextColumn, TimeRemainingColumn, TransferSpeedColumn
from rich.table import Table

console = conv.console
rainbow = conv.rainbow

GUTENDEX_BASE = "https://gutendex.com/books"
GUTENDEX_TIMEOUT = 10  # seconds; when it's down it tarpits rather than erroring fast
_GUTENDEX_RETRY_AFTER = 0.0  # per-process backoff after a Gutendex failure

# See https://www.gutenberg.org/policy/terms_of_use.html | automated
# tools are asked to use a mirror rather than www.gutenberg.org directly.
# https://www.gutenberg.org/MIRRORS.ALL has the full current list if this
# one is ever slow/down; swap it here rather than editing calls below.
MIRROR_HOST = conv.MIRROR_HOST

# Official offline catalog, per https://www.gutenberg.org/ebooks/offline_catalogs.html
# alternative to search/scraping. Used as a fallback if Gutendex is down.
CATALOG_URL = f"https://{MIRROR_HOST}/cache/epub/feeds/pg_catalog.csv.gz"
CATALOG_CACHE = conv.CATALOG_CACHE_PATH
CATALOG_DB = conv.CATALOG_DB_PATH
CATALOG_MAX_AGE_DAYS = 7
CATALOG_MAX_RESULTS = 25

REQUEST_HEADERS = {
    # Gutendex (and some mirrors) reject the bare default urllib User-Agent.
    "User-Agent": "Mozilla/5.0 (compatible; personal-library-script/1.0; +local use)",
}

# Be polite between successive downloads rather than hammering the mirror.
DOWNLOAD_DELAY_SECONDS = 1.0

SAVED_GUTENBERG_LIST = conv.SCRIPT_DIR / "Saved_gutenberg_list.txt"


def load_saved_ids() -> set[str]:
    if not SAVED_GUTENBERG_LIST.exists():
        return set()
    return {line.strip() for line in SAVED_GUTENBERG_LIST.read_text(encoding="utf-8").splitlines() if line.strip()}


def mark_saved(gutenberg_id: str):
    with SAVED_GUTENBERG_LIST.open("a", encoding="utf-8") as f:
        f.write(f"{gutenberg_id}\n")


def _get(url: str, timeout: int, show_progress: bool = False, description: str | None = None, progress_callback=None) -> bytes:
    scheme = urllib.parse.urlparse(url).scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"refusing to fetch non-http(s) URL: {url}")
    request = urllib.request.Request(url, headers=REQUEST_HEADERS)
    with urllib.request.urlopen(request, timeout=timeout) as resp:  # nosec B310 - scheme restricted to http/https above
        want_bar = show_progress and console.is_terminal
        if not want_bar and progress_callback is None:
            return resp.read()

        total_header = resp.headers.get("Content-Length")
        total = int(total_header) if total_header and total_header.isdigit() else None
        label = description or url.rsplit("/", 1)[-1]
        chunks: list[bytes] = []
        with Progress(
            TextColumn("[#fee048]{task.description}[/#fee048]"),
            BarColumn(),
            DownloadColumn(),
            TransferSpeedColumn(),
            TimeRemainingColumn(),
            console=console,
            transient=True,
            disable=not want_bar,
        ) as progress:
            task = progress.add_task(label, total=total)
            downloaded = 0
            while True:
                chunk = resp.read(64 * 1024)
                if not chunk:
                    break
                chunks.append(chunk)
                downloaded += len(chunk)
                progress.update(task, advance=len(chunk))
                if progress_callback:
                    progress_callback(downloaded, total)
        return b"".join(chunks)


def _is_transient_error(e: Exception) -> bool:
    """Only retry things a retry can plausibly fix (rate limits, 5xx, network),
    not a 404/403 that will fail identically every time."""
    if isinstance(e, urllib.error.HTTPError):
        return e.code in (408, 425, 429, 500, 502, 503, 504)
    return isinstance(e, (urllib.error.URLError, TimeoutError, ConnectionError, OSError))


def _get_with_retries(url: str, timeout: int, retries: int = 3, backoff: float = 2.0,
                      show_progress: bool = False, description: str | None = None, progress_callback=None) -> bytes:
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            return _get(url, timeout, show_progress=show_progress, description=description, progress_callback=progress_callback)
        except Exception as e:
            last_err = e
            if attempt >= retries or not _is_transient_error(e):
                break
            console.log(f"[dim yellow]Request failed (attempt {attempt}/{retries}): {e} | retrying...[/dim yellow]")
            time.sleep(backoff * attempt)
    if last_err is not None:
        raise last_err
    raise RuntimeError("Request failed without an exception")


# Gutendex path
def _get_via_curl(url: str, timeout: int) -> bytes:
    """
    Fetches a URL by shelling out to curl instead of urllib.
    """
    if shutil.which("curl") is None:
        raise FileNotFoundError("curl is not installed or not on PATH")
    result = subprocess.run(
        ["curl", "-sS", "-L", "-m", str(timeout), "-A", REQUEST_HEADERS["User-Agent"], url],
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"curl exited {result.returncode}: {result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout


def search_gutendex(query: str, max_results: int = CATALOG_MAX_RESULTS, language: str | None = None) -> list[dict]:
    """Query Gutendex, following its `next` links until max_results or the end.

    The API is paginated (~32/page); the old code only ever read page 1.
    After a failure, later calls in the same process skip it for a few
    minutes instead of paying the timeout again -- the offline catalog
    fallback handles the search meanwhile.
    """
    global _GUTENDEX_RETRY_AFTER
    if time.time() < _GUTENDEX_RETRY_AFTER:
        raise RuntimeError("Gutendex failed recently; using the offline catalog instead.")

    results: list[dict] = []
    page = 1
    try:
        while len(results) < max_results:
            url = f"{GUTENDEX_BASE}?search={urllib.parse.quote(query)}&page={page}"
            if language:
                url += f"&languages={urllib.parse.quote(language)}"
            try:
                raw = _get_via_curl(url, timeout=GUTENDEX_TIMEOUT)
            except FileNotFoundError:
                # No curl on this machine then fall back to urllib, even though
                # it's the one known to get tarpitted by Cloudflare here, so a
                # missing curl install doesn't crash the whole search.
                console.log("[dim yellow]curl not found, using urllib for Gutendex (may hang/timeout behind Cloudflare)...[/dim yellow]")
                raw = _get_with_retries(url, timeout=GUTENDEX_TIMEOUT, retries=2)
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as e:
                raise RuntimeError(f"Gutendex returned invalid JSON: {e}") from e
            page_results = data.get("results", [])
            results.extend(page_results)
            if not page_results or not data.get("next"):
                break
            page += 1
    except Exception:
        _GUTENDEX_RETRY_AFTER = time.time() + 300
        raise
    return results[:max_results]


def pick_plain_text_url(formats: dict) -> str | None:
    """Gutendex lists several encodings per book; prefer UTF-8 plain text, fall back sensibly."""
    for key in ("text/plain; charset=utf-8", "text/plain; charset=us-ascii", "text/plain"):
        if key in formats:
            return formats[key]
    for key, url in formats.items():
        if key.startswith("text/plain"):
            return url
    return None


# Official catalog path (fallback, no external API dependency)
def ensure_catalog_cached() -> Path:
    if CATALOG_CACHE.exists():
        age_days = (time.time() - CATALOG_CACHE.stat().st_mtime) / 86400
        if age_days < CATALOG_MAX_AGE_DAYS:
            return CATALOG_CACHE

    console.log("[dim]Downloading official Project Gutenberg catalog (one-time/weekly, ~14MB)...[/dim]")
    raw_gz = _get_with_retries(CATALOG_URL, timeout=60, retries=2, show_progress=True, description="Gutenberg catalog")
    csv_bytes = gzip.decompress(raw_gz)
    CATALOG_CACHE.write_bytes(csv_bytes)
    return CATALOG_CACHE


def ensure_catalog_db() -> Path:
    """Build (or reuse) a SQLite index of the official catalog CSV.

    Indexing once turns each search into a quick query instead of a full
    ~90k-row CSV scan, and lets us filter by type/language. Rebuilt only
    when the CSV cache is newer than the database.
    """
    csv_path = ensure_catalog_cached()
    if CATALOG_DB.exists() and CATALOG_DB.stat().st_mtime >= csv_path.stat().st_mtime:
        return CATALOG_DB

    tmp_db = CATALOG_DB.with_name(CATALOG_DB.name + ".tmp")
    tmp_db.unlink(missing_ok=True)
    console.log("[dim]Indexing Project Gutenberg catalog into SQLite (one-time per catalog refresh)...[/dim]")
    conn = sqlite3.connect(tmp_db)
    try:
        conn.execute(
            "CREATE TABLE books (id TEXT, title TEXT NOT NULL, authors TEXT, language TEXT, type TEXT, subjects TEXT)"
        )
        with csv_path.open("r", encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.DictReader(f)
            conn.executemany(
                "INSERT INTO books VALUES (?, ?, ?, ?, ?, ?)",
                (
                    (
                        (row.get("Text#") or "").strip(),
                        (row.get("Title") or "").strip(),
                        (row.get("Authors") or "").strip(),
                        (row.get("Language") or "").strip(),
                        (row.get("Type") or "Text").strip(),
                        (row.get("Subjects") or "").strip(),
                    )
                    for row in reader
                ),
            )
        conn.execute("CREATE INDEX idx_books_title ON books(title)")
        conn.execute("CREATE INDEX idx_books_authors ON books(authors)")
        conn.execute("CREATE INDEX idx_books_type ON books(type)")
        conn.commit()
    finally:
        conn.close()
    CATALOG_DB.unlink(missing_ok=True)
    tmp_db.replace(CATALOG_DB)
    return CATALOG_DB


def search_catalog_offline(query: str, language: str | None = None) -> list[dict]:
    db_path = ensure_catalog_db()
    tokens = [t for t in query.lower().split() if t]
    if not tokens:
        return []

    clauses = ["type = 'Text'"]
    params: list[str] = []
    for token in tokens:
        # Every token has to match (AND), not just the whole phrase as a
        # substring, so "austen emma" works when the title is "Emma".
        clauses.append("lower(title || ' ' || authors) LIKE ?")
        params.append(f"%{token}%")
    if language:
        clauses.append("language = ?")
        params.append(language)

    sql = (
        f"SELECT id, title, authors FROM books WHERE {' AND '.join(clauses)} "  # nosec B608 - static clause fragments only; values are bound parameters
        "ORDER BY CASE WHEN lower(title) LIKE ? THEN 0 ELSE 1 END, title LIMIT ?"
    )
    params.extend([f"%{query.lower()}%", str(CATALOG_MAX_RESULTS)])

    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()

    return [
        {
            "id": row[0],
            "title": row[1] or "?",
            "authors": [{"name": row[2]}] if row[2] else [],
            "formats": {},  # not known offline | resolved via candidate URLs at download time
        }
        for row in rows
    ]


def catalog_lookup_by_id(gid: str) -> dict | None:
    """Metadata for one Gutenberg ID from the SQLite catalog, or None."""
    db_path = ensure_catalog_db()
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT title, authors FROM books WHERE id = ? AND type = 'Text' LIMIT 1", (gid,)
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return {"id": gid, "title": row[0] or "?", "authors": [{"name": row[1]}] if row[1] else []}


def catalog_url_candidates(gid: str) -> list[str]:
    """Standard PG file-layout guesses, tried in order, since the offline catalog doesn't list exact URLs."""
    return [
        f"https://{MIRROR_HOST}/cache/epub/{gid}/pg{gid}.txt",
        f"https://{MIRROR_HOST}/files/{gid}/{gid}-0.txt",
        f"https://{MIRROR_HOST}/files/{gid}/{gid}.txt",
    ]


# Downloading + mirror routing
def to_mirror_url(url: str) -> str:
    """Rewrites a www.gutenberg.org download URL to use the mirror instead, per their ToS."""
    parsed = urllib.parse.urlparse(url)
    if parsed.netloc in ("www.gutenberg.org", "gutenberg.org"):
        return parsed._replace(netloc=MIRROR_HOST).geturl()
    return url


def _decode(raw: bytes) -> str:
    # utf-8-sig strips a BOM; cp1252 covers the smart quotes/dashes that
    # Gutenberg files often use (latin-1 would silently mojibake them).
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def looks_like_book_text(text: str) -> bool:
    """Reject empty pages and HTML error pages masquerading as a book."""
    stripped = text.strip()
    if len(stripped) < 200:
        return False
    head = stripped[:2000].lower()
    if head.startswith("<!doctype") or head.startswith("<html") or "<html" in head[:300]:
        return False
    return True


def gutenberg_id_from_url(url: str) -> str | None:
    """Pull the book ID out of a Gutenberg download URL, if it has one."""
    for pattern in (r"/cache/epub/(\d+)/", r"/files/(\d+)/", r"/(\d+)/\1(?:-0)?\.txt"):
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    return None


def download_text(url: str, use_cache: bool = True, show_progress: bool = True, progress_callback=None) -> str:
    mirror_url = to_mirror_url(url)
    gid = gutenberg_id_from_url(url)
    raw_cache = cache.get_raw_cache() if (use_cache and gid) else None
    if raw_cache is not None:
        cached = raw_cache.get(gid, mirror_url)
        if cached is not None:
            console.log(f"[dim]Using cached download for Gutenberg #{gid}[/dim]")
            return cached

    description = f"Gutenberg #{gid}" if gid else mirror_url.rsplit("/", 1)[-1]
    try:
        raw = _get_with_retries(mirror_url, timeout=30, retries=2, show_progress=show_progress, description=description, progress_callback=progress_callback)
    except Exception as e:
        allow_main = os.environ.get("GUTENBERG_ALLOW_MAIN_SITE", "").strip().lower() in ("1", "true", "yes")
        if mirror_url != url and allow_main:
            console.log(f"[dim yellow]Mirror fetch failed ({e}), falling back to gutenberg.org directly (GUTENBERG_ALLOW_MAIN_SITE is set).[/dim yellow]")
            raw = _get_with_retries(url, timeout=30, retries=2, show_progress=show_progress, description=description, progress_callback=progress_callback)
        elif mirror_url != url:
            raise RuntimeError(
                f"Mirror fetch failed ({e}). Refusing to hit gutenberg.org directly "
                "(against its automated-access ToS); set GUTENBERG_ALLOW_MAIN_SITE=1 to override."
            ) from e
        else:
            raise
    text = _decode(raw)
    if not looks_like_book_text(text):
        raise ValueError(f"Downloaded content from {mirror_url} does not look like book text (HTML error page or empty response).")
    if raw_cache is not None:
        raw_cache.set(gid, mirror_url, text)
    return text


def download_text_trying_candidates(urls: list[str], use_cache: bool = True, show_progress: bool = True, progress_callback=None) -> str:
    last_err = None
    for url in urls:
        try:
            return download_text(url, use_cache=use_cache, show_progress=show_progress, progress_callback=progress_callback)
        except Exception as e:
            last_err = e
            continue
    raise last_err if last_err else RuntimeError("No candidate URLs given")

def show_results(results: list[dict], saved_ids: set[str]) -> None:
    table = Table(title="Search results")
    table.add_column("#", style="bold")
    table.add_column("Title")
    table.add_column("Author")
    table.add_column("Gutenberg ID")
    table.add_column("Status")

    for i, book in enumerate(results, start=1):
        authors = ", ".join(a.get("name", "?") for a in book.get("authors", [])) or "Unknown"
        gid = str(book["id"])
        status = "[dim]already saved[/dim]" if gid in saved_ids else ""
        table.add_row(str(i), book.get("title", "?"), authors, gid, status)

    console.print(table)


def run(args=None):
    conv.ensure_data_repo_exists()
    saved_ids = load_saved_ids()

    if args and args.query:
        query = args.query.strip()
    else:
        query = console.input("[#51CF66]Search Project Gutenberg for[/#51CF66] (title/author, or blank to quit): ").strip()
    if not query:
        return

    language = args.language if args else None
    preferred = args.source if args else "auto"

    def search_catalog():
        return search_catalog_offline(query, language=language)

    def search_gutendex_cached():
        search_cache = cache.get_cache("gutendex")
        cache_key = f"search|{query}|{language}|{CATALOG_MAX_RESULTS}"
        cached = search_cache.get(cache_key)
        if cached is not None:
            console.log("[dim]Using cached Gutendex results.[/dim]")
            return cached
        found = search_gutendex(query, language=language)
        if found:
            search_cache.set(cache_key, found)
        return found

    results = None
    source = None
    # The offline catalog is fast (~0.1s) and complete; Gutendex is flaky and
    # can stall for the whole timeout. Prefer the catalog, then try Gutendex
    # only if it had nothing (or was explicitly requested).
    if preferred in ("auto", "catalog"):
        console.log(f"[dim]Searching the offline catalog for[/dim] '{query}'...")
        try:
            results = search_catalog()
            source = "catalog"
        except Exception as e:
            console.log(f"[bold dark_red]Catalog search failed:[/bold dark_red] {e}")
    if not results and preferred in ("auto", "gutendex"):
        console.log(f"[dim]Searching Gutendex for[/dim] '{query}'...")
        try:
            results = search_gutendex_cached()
            source = "gutendex"
        except Exception as e:
            console.log(f"[bold dark_red]Gutendex search failed:[/bold dark_red] {e}")
    if results is None:
        console.log("[bold dark_red]No search source worked.[/bold dark_red]")
        return

    if not results:
        console.log("[dim bright_black]No results.[/dim bright_black]")
        return

    show_results(results, saved_ids)

    if args and args.pick:
        choice_input = args.pick
    else:
        choice_input = console.input(
            "\n[#b5e3fb]Enter numbers to download[/#b5e3fb] ([bright_yellow]comma-separated, blank = cancel[/bright_yellow]): "
        ).strip()
    if not choice_input:
        return

    try:
        choices = [int(x.strip()) for x in choice_input.split(",") if x.strip()]
    except ValueError:
        console.log("[#b43cb8]Please enter valid numbers.[/#b43cb8]")
        return

    selected = [results[c - 1] for c in choices if 1 <= c <= len(results)]
    if not selected:
        console.log("[#b43cb8]No valid selections.[/#b43cb8]")
        return

    # Show exactly what's about to be named/grouped, instead of the group
    # and base-name prompts below floating with no context.
    console.print("\n[bold #74c7ec]Selected for download:[/bold #74c7ec]")
    for book in selected:
        authors = ", ".join(a.get("name", "?") for a in book.get("authors", [])) or "Unknown"
        console.print(f"  [#FF8C42]-{book.get('title', '?')}[/#FF8C42] [dim]by {authors}[/dim] (Gutenberg #{book['id']})")

    if args and args.group is not None:
        custom_group = args.group.strip()
    else:
        custom_group = console.input(
            "\n[#cf2c2f]Group/series name[/#cf2c2f] for the books listed above "
            "([bright_yellow]blank = auto-detect per title, X = exit[/bright_yellow]): "
        ).strip()
    if custom_group.lower() == "x":
        console.log("[#ee243e]Conversion is [strike]cancelled[/strike] by user[/#ee243e]")
        return

    # Group either by the single name the user gave, or per-title
    # auto-detection.
    groups: dict[str, list[dict]] = {}
    for book in selected:
        title = book.get("title", "?")
        group_name = custom_group if custom_group else conv.derive_group_name(title)
        groups.setdefault(group_name, []).append(book)

    group_base_names = {}
    for group_name, books_in_group in groups.items():
        console.print(f"\n[bold #eda90c]Group '{group_name}'[/bold #eda90c] contains:")
        for book in books_in_group:
            console.print(f"  [#FF8C42]-{book.get('title', '?')}[/#FF8C42] (Gutenberg #{book['id']})")
        for problem in conv.validate_group_name(group_name):
            console.log(f"[dim yellow]Group sign: {problem}[/dim yellow]")
        first_book = books_in_group[0]
        first_author = ", ".join(a.get("name", "?") for a in first_book.get("authors", []))
        suggestion = conv.suggest_base_name(first_book.get("title", "?"), first_author, group_name)
        while True:
            if args and args.base:
                base_name = args.base.strip()
            else:
                base_name = console.input(
                    f"[bold cyan]Base name[/bold cyan] for group [bold #eda90c]'{group_name}'[/bold #eda90c] "
                    f"([#74c7ec]max {conv.MAX_BASE_NAME} chars[/#74c7ec], [bright_yellow]Enter = '{suggestion}'[/bright_yellow]): "
                ).strip()
            if not base_name:
                base_name = suggestion
                if not base_name:
                    console.log("[italic red]Base name cannot be empty[/italic red]")
                    continue
            if len(base_name) > conv.MAX_BASE_NAME:
                console.log(f"[bold bright_red]Base name should not be more than {conv.MAX_BASE_NAME} characters[/bold bright_red]")
                continue
            safe = conv.safe_base_name(base_name)
            if safe != base_name:
                console.log(f"[dim yellow]Using '{safe}' (removed characters unsafe in file names).[/dim yellow]")
            group_base_names[group_name] = safe
            break

    downloaded_any = False
    for group_name, books_in_group in groups.items():
        output_path = conv.DATA_REPO_DIR / group_name
        output_path.mkdir(parents=True, exist_ok=True)
        base_name = group_base_names[group_name]

        # Highest existing number + 1, not file count, so gaps never cause
        # an overwrite; only advance it for books actually saved.
        volume_num = conv.next_volume_number(output_path, base_name)

        for book in books_in_group:
            gid = str(book["id"])
            title = book.get("title", "?")

            if gid in saved_ids:
                console.log(f"[yellow][SKIP][/yellow] '{title}' (Gutenberg #{gid}) already downloaded before")
                continue

            if source == "gutendex":
                text_url = pick_plain_text_url(book.get("formats", {}))
                candidates = [text_url] if text_url else []
            else:
                candidates = catalog_url_candidates(gid)

            if not candidates:
                console.log(f"[dim yellow]No plain-text format available for[/dim yellow] '{title}', skipping")
                continue

            console.log(f"[#fee048]Downloading[/#fee048]: [#FF8C42]{title}[/#FF8C42] (Gutenberg #{gid}) [dim]-> group '{group_name}'[/dim]")
            try:
                raw_text = download_text_trying_candidates(candidates)
            except Exception as e:
                console.log(f"[dim dark_red]Download failed for '{title}':[/dim dark_red] {e}")
                continue

            cleaned = conv.clean_text(raw_text)
            final_text = conv.limit_blank_lines(cleaned, max_blank=1)
            report = conv.validate_text(final_text)
            for summary_line in conv.format_report(report):
                console.log(f"[dim]{summary_line}[/dim]")

            leftover = conv.find_leftover_gutenberg_mentions(final_text)
            if leftover:
                console.log(f"[bold yellow]Warning:[/bold yellow] '{title}' still mentions 'Gutenberg' {len(leftover)} time after cleaning | review before publishing! :")
                for line in leftover[:5]:
                    console.log(f"  [dim]{line[:100]}[/dim]")
                if args and args.yes:
                    proceed = "y"
                else:
                    proceed = console.input("  [#b5e3fb]Save anyway?[/#b5e3fb] ([bold #71bc18]Y[/bold #71bc18]/[#ffdb4f]N[/#ffdb4f]): ").strip().lower()
                if proceed != "y":
                    console.log(f"[dim bright_black]Skipped '{title}'.[/dim bright_black]")
                    continue

            txt_filename = f"{base_name} V{volume_num}P.txt"
            txt_path = output_path / txt_filename
            conv.atomic_write_text(txt_path, final_text)

            author = ", ".join(a.get("name", "?") for a in book.get("authors", [])) or None
            conv.write_book_metadata(txt_path, {
                "source": "gutenberg",
                "gutenberg_id": gid,
                "title": title,
                "author": author,
            })

            mark_saved(gid)
            saved_ids.add(gid)
            downloaded_any = True
            volume_num += 1
            console.log(f"[#aae965]Saved[/#aae965] -> {txt_path}")

            time.sleep(DOWNLOAD_DELAY_SECONDS)

    if not downloaded_any:
        console.log("[dim bright_black]Nothing new downloaded, skipping manifest publish.[/dim bright_black]")
        return

    console.log("[italic #ffa6c4]Gutenberg import complete![/italic #ffa6c4]")
    if args and args.no_publish:
        console.log("[dim bright_black]Skipped publish (--no-publish).[/dim bright_black]")
    else:
        conv.publish_to_github(conv.DATA_REPO_DIR)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Search and download public-domain books from Project Gutenberg.",
    )
    parser.add_argument("--query", help="search term; skips the interactive search prompt")
    parser.add_argument("--pick", help="comma-separated result numbers to download")
    parser.add_argument("--language", help="filter by language code (e.g. en, fr)")
    parser.add_argument("--source", choices=["auto", "catalog", "gutendex"], default="auto",
                        help="search source (default: catalog first, Gutendex if empty)")
    parser.add_argument("--group", help="group/series folder name (default: auto-detect per title)")
    parser.add_argument("--base", help=f"base file name for every group (max {conv.MAX_BASE_NAME} chars)")
    parser.add_argument("--yes", action="store_true", help="save even when leftover Gutenberg mentions are found")
    parser.add_argument("--no-publish", action="store_true", help="don't rebuild/offer to push index.json")
    return parser.parse_args(argv)


if __name__ == "__main__":
    from rich.panel import Panel
    console.print(Panel.fit(rainbow("Ea-nasir's Public Domain Bookshelf")))
    try:
        run(parse_args())
    except KeyboardInterrupt:
        console.log("[#ee243e]Cancelled.[/#ee243e]")