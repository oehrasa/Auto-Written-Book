"""Content-based duplicate detection for the published library."""
import hashlib
import json
import re
from pathlib import Path


def normalize_text(text: str) -> str:
    """Whitespace/case-insensitive form so the same book hashes the same."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip().lower()


def text_hash(text: str) -> str:
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()


def iter_library_metadata(repo_root: Path):
    """Yield ``(txt_path, metadata_dict)`` for every annotated book."""
    repo_root = Path(repo_root)
    if not repo_root.exists():
        return
    for meta_path in sorted(repo_root.glob("*/*.meta.json")):
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        txt_path = meta_path.with_name(meta_path.name[: -len(".meta.json")] + ".txt")
        yield txt_path, data


def find_by_hash(content_hash: str, repo_root: Path) -> list[Path]:
    """Books whose sidecar records the same content hash."""
    matches = []
    for txt_path, data in iter_library_metadata(repo_root):
        if data.get("content_sha256") == content_hash:
            matches.append(txt_path)
    return matches


def find_by_title(title: str, repo_root: Path, threshold: float = 0.9) -> list[tuple[float, Path]]:
    """Fuzzy matches against recorded titles, best first."""
    from difflib import SequenceMatcher

    if not title:
        return []
    matches = []
    for txt_path, data in iter_library_metadata(repo_root):
        candidate = data.get("title") or txt_path.stem
        score = SequenceMatcher(None, title.lower(), candidate.lower()).ratio()
        if score >= threshold:
            matches.append((score, txt_path))
    return sorted(matches, key=lambda pair: pair[0], reverse=True)


def duplicate_report(text: str, title: str, repo_root: Path) -> dict:
    """Summary used before importing: exact hash matches and fuzzy title matches."""
    content_hash = text_hash(text)
    return {
        "content_sha256": content_hash,
        "exact": find_by_hash(content_hash, repo_root),
        "similar": find_by_title(title, repo_root) if title else [],
    }
