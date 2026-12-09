"""Validation rules for library submissions (stdlib only).

This file is deliberately self-contained so it can be copied into the
Ashurbanipal repo's ``tools/`` folder and imported by its CI validator.
Nothing here touches the network, git, or the local configuration.
"""
import hashlib
import json
import re
from pathlib import Path

SCHEMA_VERSION = 1
ALLOWED_SOURCES = {"gutenberg"}  # v1 policy: Project Gutenberg only
ALLOWED_LICENSES = {"public-domain-us", "cc0-1.0"}
REQUIRED_FIELDS = (
    "schema_version", "source", "source_id", "source_url",
    "license", "public_domain_basis", "attestation", "content_sha256",
)
MAX_RAW_BYTES = 20 * 1024 * 1024
MAX_NOTE_CHARS = 500

# Mirrors BookPages/additional safety: never let these reach the game.
_BIDI_CHARS = {
    "\u202a", "\u202b", "\u202c", "\u202d", "\u202e",
    "\u2066", "\u2067", "\u2068", "\u2069",
}
_ALLOWED_FILES = {"raw.txt", "submission.json"}
_GUTENBERG_HOSTS = {"www.gutenberg.org", "gutenberg.org"}
_WINDOWS_RESERVED = {"con", "prn", "aux", "nul"} | {
    f"{prefix}{i}" for prefix in ("com", "lpt") for i in range(1, 10)
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_directory_name(name: str) -> list[str]:
    problems = []
    if not name or name in (".", ".."):
        problems.append("submission folder name is empty or reserved")
    if any(ch in name for ch in '<>:"/\\|?*'):
        problems.append(f"submission folder name has an illegal character: {name!r}")
    if name != name.strip() or name.endswith("."):
        problems.append(f"submission folder name has unsafe whitespace/dot: {name!r}")
    if name.split(".")[0].lower() in _WINDOWS_RESERVED:
        problems.append(f"submission folder name is reserved on Windows: {name!r}")
    return problems


def validate_metadata(data) -> list[str]:
    problems = []
    if not isinstance(data, dict):
        return ["submission.json must be a JSON object"]

    for field in REQUIRED_FIELDS:
        if field not in data:
            problems.append(f"missing field: {field}")
    if problems:
        return problems

    if data["schema_version"] != SCHEMA_VERSION:
        problems.append(f"schema_version must be {SCHEMA_VERSION}")
    if data["source"] not in ALLOWED_SOURCES:
        problems.append(f"source must be one of {sorted(ALLOWED_SOURCES)} (v1 accepts Gutenberg only)")
    if not re.fullmatch(r"\d{1,7}", str(data["source_id"])):
        problems.append("source_id must be a Gutenberg numeric ID")
    if data["license"] not in ALLOWED_LICENSES:
        problems.append(f"license must be one of {sorted(ALLOWED_LICENSES)}")

    url = str(data["source_url"])
    match = re.match(r"https?://([^/]+)/", url)
    if not match or match.group(1).lower() not in _GUTENBERG_HOSTS:
        problems.append("source_url must point at gutenberg.org")

    basis = data["public_domain_basis"]
    if not isinstance(basis, str) or not 10 <= len(basis) <= 500:
        problems.append("public_domain_basis must be a 10-500 character explanation")

    if data["attestation"] is not True:
        problems.append("attestation must be true")

    if not re.fullmatch(r"[0-9a-f]{64}", str(data["content_sha256"])):
        problems.append("content_sha256 must be 64 lowercase hex characters")

    if "note" in data and (not isinstance(data["note"], str) or len(data["note"]) > MAX_NOTE_CHARS):
        problems.append(f"note must be a string of at most {MAX_NOTE_CHARS} characters")

    return problems


def validate_raw_text(data: bytes, max_bytes: int = MAX_RAW_BYTES) -> list[str]:
    problems = []
    if not data:
        return ["raw.txt is empty"]
    if len(data) > max_bytes:
        problems.append(f"raw.txt is {len(data)} bytes (max {max_bytes})")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        return problems + [f"raw.txt is not valid UTF-8: {e}"]

    if not text.strip():
        problems.append("raw.txt contains only whitespace")
    controls = sum(1 for ch in text if ch not in "\n\t" and (ord(ch) < 32 or 0x7F <= ord(ch) <= 0x9F))
    bidi = sum(1 for ch in text if ch in _BIDI_CHARS)
    if controls:
        problems.append(f"raw.txt has {controls} control character(s)")
    if bidi:
        problems.append(f"raw.txt has {bidi} bidi override/isolate character(s)")

    head = text.lstrip()[:300].lower()
    if head.startswith("<!doctype") or head.startswith("<html") or "<html" in head:
        problems.append("raw.txt looks like an HTML page, not book text")
    return problems


def load_submission(directory: Path) -> tuple[dict, bytes]:
    directory = Path(directory)
    metadata = json.loads((directory / "submission.json").read_text(encoding="utf-8"))
    raw = (directory / "raw.txt").read_bytes()
    return metadata, raw


def validate_submission_dir(directory: Path, max_bytes: int = MAX_RAW_BYTES) -> list[str]:
    """All problems with one ``submissions/<id>/`` folder (empty list = valid)."""
    directory = Path(directory)
    if not directory.is_dir():
        return [f"not a directory: {directory}"]

    problems = safe_directory_name(directory.name)
    if directory.is_symlink():
        problems.append("submission folder must not be a symlink")

    entries = list(directory.iterdir())
    names = {entry.name for entry in entries}
    for entry in entries:
        if entry.is_symlink():
            problems.append(f"symlink not allowed: {entry.name}")
        elif not entry.is_file():
            problems.append(f"only plain files allowed: {entry.name}")
    missing = _ALLOWED_FILES - names
    extra = names - _ALLOWED_FILES
    if missing:
        problems.append(f"missing file(s): {', '.join(sorted(missing))}")
    if extra:
        problems.append(f"unexpected file(s): {', '.join(sorted(extra))}")
    if missing:
        return problems

    try:
        metadata, raw = load_submission(directory)
    except Exception as e:
        return problems + [f"could not read submission: {e}"]

    problems += validate_metadata(metadata)
    problems += validate_raw_text(raw, max_bytes=max_bytes)
    if isinstance(metadata, dict) and metadata.get("content_sha256") != sha256_bytes(raw):
        problems.append("content_sha256 does not match raw.txt")
    return problems
