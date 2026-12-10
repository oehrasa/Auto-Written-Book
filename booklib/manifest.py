"""Book metadata sidecars, volume numbering and the GitHub Pages manifest."""
import json
import re
import time
from pathlib import Path
from urllib.parse import quote

from .config import GITHUB_PAGES_BASE, MANIFEST_PATH
from .ui import console


def atomic_write_text(path: Path, text: str, encoding: str = "utf-8"):
    """Write via a temp file + rename so a crash never leaves a truncated file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    # newline="\n" keeps output LF even on Windows -- the Minecraft
    # importer expects plain LF text.
    with tmp.open("w", encoding=encoding, newline="\n") as f:
        f.write(text)
    tmp.replace(path)

def next_volume_number(folder: Path, base_name: str) -> int:
    """Next free volume number for `Base VnP.txt`, based on the highest existing
    number rather than how many files exist -- counting files reused a number
    whenever the folder had a gap (V1, V3 -> next would collide with V3)."""
    pattern = re.compile(rf"^{re.escape(base_name)} V(\d+)P\.txt$")
    numbers = [
        int(m.group(1))
        for p in folder.glob(f"{base_name} V*P.txt")
        if (m := pattern.match(p.name))
    ]
    return max(numbers, default=0) + 1

def metadata_path_for(txt_path: Path) -> Path:
    """Sidecar metadata file for a given book .txt -- same folder, same stem, .meta.json suffix."""
    return txt_path.with_name(txt_path.stem + ".meta.json")

def _clean_metadata_value(value):
    # Titles/authors from Gutenberg or PDFs can contain newlines; the manifest
    # and the in-game display expect single-line strings.
    if isinstance(value, str):
        return " ".join(value.split())
    return value


def _sanitize_metadata(data: dict) -> dict:
    return {key: _clean_metadata_value(value) for key, value in data.items() if value}


def write_book_metadata(txt_path: Path, metadata: dict):
    """
    Writes a small sidecar JSON next to a book's .txt file

    build_manifest() reads this automatically if present; a .txt with no
    matching sidecar (e.g. anything converted before this existed, or a
    plain PDF conversion with no known author) just falls back to the
    old filename-derived title, same as always.
    """
    meta_path = metadata_path_for(txt_path)
    # Only record what's actually known, an empty/None field is omitted
    # rather than written as null, so callers can just check truthiness.
    clean = _sanitize_metadata(metadata)
    atomic_write_text(meta_path, json.dumps(clean, indent=2, ensure_ascii=False))

def read_book_metadata(txt_path: Path) -> dict:
    """Reads the sidecar written by write_book_metadata(), or {} if there isn't one / it's unreadable."""
    meta_path = metadata_path_for(txt_path)
    if not meta_path.exists():
        return {}
    try:
        return _sanitize_metadata(json.loads(meta_path.read_text(encoding="utf-8")))
    except Exception:
        return {}

RESERVED_DIRS = {"submissions", "backups", "tools", ".github"}


def build_manifest(repo_root: Path) -> list[dict]:
    """
    Walks the group folders under repo_root and rebuilds the manifest from
    what's actually on disk (rather than just what was converted this run),
    so index.json always reflects the full library.

    "title" stays the old filename derived label (folder-safe, always
    present) for backward compatibility. Where a metadata sidecar exists
    (see write_book_metadata()), "book_title" and/or "author" are added
    alongside it with the real title/author, index.html
    can prefer those when present and fall back to "title" otherwise.
    """
    entries = []
    if not repo_root.exists():
        return entries
    for group_dir in sorted(p for p in repo_root.iterdir() if p.is_dir() and not p.name.startswith('.') and p.name not in RESERVED_DIRS):
        for txt_file in sorted(group_dir.glob("*.txt")):
            relative = f"{group_dir.name}/{txt_file.name}"
            url = f"{GITHUB_PAGES_BASE}/{quote(relative)}"
            entry = {
                "group": group_dir.name,
                "title": txt_file.stem,
                "file": relative,
                "url": url,
            }
            meta = read_book_metadata(txt_file)
            if meta.get("title"):
                entry["book_title"] = meta["title"]
            if meta.get("author"):
                entry["author"] = meta["author"]
            if meta.get("source"):
                entry["source"] = meta["source"]
            if meta.get("gutenberg_id"):
                entry["gutenberg_id"] = meta["gutenberg_id"]
            entries.append(entry)
    return entries

def write_manifest(entries: list[dict]):
    payload = {
        "generated": int(time.time()),
        "books": entries,
    }
    atomic_write_text(MANIFEST_PATH, json.dumps(payload, indent=2, ensure_ascii=False))
    console.log(f"[#aae965]Wrote manifest[/#aae965] with [#74c7ec]{len(entries)}[/#74c7ec] book(s) to [underline]{MANIFEST_PATH.name}[/underline]")
