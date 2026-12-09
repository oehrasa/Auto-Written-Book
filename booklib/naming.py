"""Suggest short, filesystem-safe base names for the Minecraft title budget.

The goal is the fullest readable title that fits ``MAX_BASE_NAME`` characters
without ever cutting a word in half. Volume/chapter markers and bracketed
metadata are dropped first, and if the title is too long the stop-words are
dropped before any content word is.
"""
import re

from .config import MAX_BASE_NAME
from .mcformat import safe_base_name

_STOP_WORDS = {
    "a", "an", "and", "as", "at", "be", "been", "but", "by", "for", "from",
    "in", "into", "is", "it", "of", "on", "or", "the", "to", "was", "were",
    "with",
}

_EXTENSION_RE = re.compile(r"\.(?:pdf|txt|epub|md|docx?|rtf)$", re.IGNORECASE)
_BRACKETS_RE = re.compile(r"[\[(（【][^\])）】]*[\])）】]")
_VOLUME_RE = re.compile(
    r"\b(?:volume|vol|v|chapter|ch|part|episode|ep|book)\s*\.?\s*\d+\b",
    re.IGNORECASE,
)
_LEADING_NUMBER_RE = re.compile(r"^\s*\d+\s*[-.:)]?\s*")
_ALLOWED_PUNCT_RE = re.compile(r"[^\w\s'\-]", re.UNICODE)


def _is_content_word(word: str) -> bool:
    return bool(re.search(r"[^\W\d_]", word, re.UNICODE)) and not word.isdigit()


def _title_tokens(title: str) -> list[str]:
    text = _EXTENSION_RE.sub("", title or "")
    text = _BRACKETS_RE.sub(" ", text)
    text = _VOLUME_RE.sub(" ", text)
    text = _LEADING_NUMBER_RE.sub("", text)
    text = text.replace("_", " ")
    text = _ALLOWED_PUNCT_RE.sub(" ", text)
    tokens = []
    for token in text.split():
        token = token.strip("-'")
        if token and _is_content_word(token):
            tokens.append(token)
    return tokens


def _pack(tokens: list[str], max_len: int) -> str:
    """Greedily add whole words while they fit -- a word is never split."""
    out: list[str] = []
    for token in tokens:
        candidate = " ".join(out + [token])
        if len(candidate) <= max_len:
            out.append(token)
    return " ".join(out)


def _surname(author: str) -> str:
    author = (author or "").strip()
    if not author:
        return ""
    if "," in author:
        author = author.split(",")[0]
    tokens = [t for t in re.split(r"\s+", author) if t]
    return tokens[-1] if tokens else ""


def suggest_base_name(title: str, author: str = "", group: str = "") -> str:
    """Best short base name for a book, capped at ``MAX_BASE_NAME`` chars.

    Falls back through title -> author surname -> group -> "Book", always on
    whole-word boundaries.
    """
    max_len = MAX_BASE_NAME
    tokens = _title_tokens(title)

    # Keep stop-words when the whole title fits; otherwise drop them first.
    if tokens and len(" ".join(tokens)) <= max_len:
        candidate = _pack(tokens, max_len)
    else:
        content = [t for t in tokens if t.lower() not in _STOP_WORDS]
        candidate = _pack(content or tokens, max_len)

    for fallback in (_surname(author), group):
        if candidate:
            break
        candidate = _pack(_title_tokens(fallback) or [fallback.strip()], max_len)
        candidate = candidate if candidate else ""

    if not candidate:
        candidate = "Book"

    return safe_base_name(candidate) or "Book"
