"""Read embedded title/author metadata from a PDF, defensively.

PDF metadata is frequently junk ("Microsoft Word - draft.docx", creator
names, empty strings), so values are filtered before being offered as a
prompt default.
"""
from pathlib import Path

_BAD_AUTHORS = {
    "administrator", "admin", "user", "owner", "unknown", "author",
    "microsoft office user", "windows user",
}
_BAD_TITLE_HINTS = (".doc", ".docx", ".pdf", ".indd", ".qxd", "untitled", "microsoft word")


def _clean(value) -> str:
    if not value:
        return ""
    return " ".join(str(value).replace("\x00", " ").split())


def _good_title(title: str, stem: str) -> bool:
    if len(title) < 3 or len(title) > 200:
        return False
    lowered = title.lower()
    if lowered == stem.lower():
        return False
    return not any(hint in lowered for hint in _BAD_TITLE_HINTS)


def _good_author(author: str) -> bool:
    if len(author) < 2 or len(author) > 120:
        return False
    return author.lower() not in _BAD_AUTHORS


def read_pdf_metadata(pdf_path: Path) -> dict:
    """Return ``{"title": str, "author": str}`` (only usable values included)."""
    info = {}
    try:
        try:
            from pypdf import PdfReader
        except ImportError:
            from PyPDF2 import PdfReader
        with Path(pdf_path).open("rb") as f:
            reader = PdfReader(f)
            info = reader.metadata or {}
    except Exception:
        return {}

    stem = Path(pdf_path).stem
    title = _clean(info.get("/Title") or info.get("Title"))
    author = _clean(info.get("/Author") or info.get("Author"))

    result = {}
    if _good_title(title, stem):
        result["title"] = title
    if _good_author(author):
        result["author"] = author
    return result
