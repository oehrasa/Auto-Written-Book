"""Approximate the Minecraft book paging rules enforced by the AutoBookshelf addon.

The authoritative implementation is ``BookPages.java`` in the addon:
``MAX_PAGE_CHARS = 1024``, ``MAX_PAGE_WIDTH = 114``, ``MAX_PAGE_HEIGHT = 128``,
and the importer signs at most 100 pages per book.

Python has no Minecraft font, so width/height checks here are approximations
(with a conservative character-width table); the character cap is exact. The
point is to catch a bad source file *before* it reaches the game, not to
reproduce the renderer pixel for pixel.
"""
import re
import unicodedata
from dataclasses import dataclass, field

from .config import (
    MC_LINE_HEIGHT_PX,
    MC_PAGE_MAX_CHARS,
    MC_PAGE_MAX_HEIGHT_PX,
    MC_PAGE_MAX_WIDTH_PX,
    MC_PAGES_PER_BOOK,
    MC_SIGN_LINE_WIDTH_PX,
    MC_SIGN_LINES,
)

# Control characters that must never reach the book: C0/C1 (except \n and \t)
# and the bidi overrides/isolates used by "Trojan Source" style tricks.
_BIDI_CHARS = {
    "\u202a", "\u202b", "\u202c", "\u202d", "\u202e",
    "\u2066", "\u2067", "\u2068", "\u2069",
}

_NARROW = set("il.,:;'!|")
_ONE_PX_WIDE = set(" ")

_CHAPTER_RE = re.compile(
    r"^\s*(?:chapter|part|book|volume|prologue|epilogue|interlude|afterword|"
    r"appendix|section|act)\b[\s.:\-\u2013\u2014]*(.*)$",
    re.IGNORECASE,
)

_WINDOWS_RESERVED = {"con", "prn", "aux", "nul"} | {
    f"{prefix}{i}" for prefix in ("com", "lpt") for i in range(1, 10)
}


def char_width(ch: str) -> int:
    """Rough advance width in pixels for Minecraft's default font."""
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 12
    if ch in _ONE_PX_WIDE:
        return 4
    if ch in _NARROW:
        return 2
    if ch in "mwMW@":
        return 6
    return 6


def text_width(text: str) -> int:
    return sum(char_width(ch) for ch in text)


def wrap_line(line: str, max_width: int = MC_PAGE_MAX_WIDTH_PX) -> list[str]:
    """Word-wrap one source line to the page width, hard-splitting long words."""
    if not line:
        return [""]
    out: list[str] = []
    current = ""
    for word in line.split(" "):
        candidate = word if not current else current + " " + word
        if text_width(candidate) <= max_width:
            current = candidate
            continue
        if current:
            out.append(current)
            current = ""
        while text_width(word) > max_width:
            take = ""
            for ch in word:
                if text_width(take + ch) > max_width:
                    break
                take += ch
            if not take:
                take = word[0]
            out.append(take)
            word = word[len(take):]
        current = word
    if current or not out:
        out.append(current)
    return out


def paginate(
    lines: list[str],
    max_chars: int = MC_PAGE_MAX_CHARS,
    max_width: int = MC_PAGE_MAX_WIDTH_PX,
    max_height: int = MC_PAGE_MAX_HEIGHT_PX,
) -> list[str]:
    """Approximate ``BookPages.convertLinesToPages`` for a list of source lines."""
    max_lines = max(1, max_height // MC_LINE_HEIGHT_PX)
    pages: list[str] = []
    current: list[str] = []
    current_chars = 0

    def flush():
        nonlocal current, current_chars
        if current:
            pages.append("\n".join(current))
            current = []
            current_chars = 0

    for line in lines:
        for visual in wrap_line(line, max_width):
            added = len(visual) + 1
            if current and (current_chars + added >= max_chars or len(current) + 1 > max_lines):
                flush()
            current.append(visual)
            current_chars += added
    flush()
    return pages


@dataclass
class Issue:
    severity: str  # "error" | "warning"
    code: str
    message: str
    line: int | None = None


@dataclass
class Chapter:
    line: int
    title: str


@dataclass
class SplitPart:
    number: int
    start_page: int  # 1-based, inclusive
    end_page: int    # 1-based, inclusive
    chapters: list[str] = field(default_factory=list)
    cut_at_chapter: bool = False

    @property
    def page_count(self) -> int:
        return self.end_page - self.start_page + 1


@dataclass
class Report:
    issues: list[Issue]
    pages: int
    parts: int
    chapters: list[Chapter]
    split_plan: list[SplitPart]

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "warning"]


def _text_issues(text: str) -> list[Issue]:
    issues: list[Issue] = []
    if not text.strip():
        issues.append(Issue("error", "empty", "Text is empty."))
        return issues

    bad_controls = 0
    bidi = 0
    replacement = 0
    for ch in text:
        code = ord(ch)
        if ch in "\n\t":
            continue
        if ch in _BIDI_CHARS:
            bidi += 1
        elif code < 32 or 0x7F <= code <= 0x9F:
            bad_controls += 1
        elif ch == "\uFFFD":
            replacement += 1

    if bad_controls:
        issues.append(Issue("error", "control-chars", f"{bad_controls} control character(s) found."))
    if bidi:
        issues.append(Issue("error", "bidi-chars", f"{bidi} bidi override/isolate character(s) found."))
    if replacement:
        issues.append(Issue("warning", "replacement-chars", f"{replacement} U+FFFD replacement character(s); text may be mis-decoded."))
    return issues


def find_chapters(lines: list[str]) -> list[Chapter]:
    chapters = []
    for index, line in enumerate(lines):
        match = _CHAPTER_RE.match(line)
        if match and len(line.strip()) <= 80:
            chapters.append(Chapter(index, line.strip()))
    return chapters


def _chapter_pages(pages: list[str]) -> dict[int, str]:
    """Map 1-based page number -> first chapter title found on that page."""
    found: dict[int, str] = {}
    for page_number, page in enumerate(pages, start=1):
        for line in page.split("\n"):
            match = _CHAPTER_RE.match(line)
            if match and len(line.strip()) <= 80:
                found.setdefault(page_number, line.strip())
                break
    return found


def build_split_plan(
    pages: list[str],
    pages_per_book: int = MC_PAGES_PER_BOOK,
) -> list[SplitPart]:
    """Group pages into books, preferring to cut just before a new chapter."""
    chapter_pages = _chapter_pages(pages)
    parts: list[SplitPart] = []
    start = 1
    total = len(pages)
    while start <= total:
        ideal_end = min(start + pages_per_book - 1, total)
        end = ideal_end
        cut = False
        if ideal_end < total:
            candidates = [p for p in chapter_pages if start < p <= ideal_end]
            if candidates:
                latest = candidates[-1]
                # Cut before the *latest* chapter that still fits, but only
                # if that doesn't leave a mostly-empty book behind.
                if latest - start >= pages_per_book * 0.5:
                    end = latest - 1
                    cut = True
        chapters = [chapter_pages[p] for p in sorted(chapter_pages) if start <= p <= end]
        parts.append(SplitPart(len(parts) + 1, start, end, chapters, cut))
        start = end + 1
    return parts


def validate_text(
    text: str,
    pages_per_book: int = MC_PAGES_PER_BOOK,
    max_chars: int = MC_PAGE_MAX_CHARS,
    max_width: int = MC_PAGE_MAX_WIDTH_PX,
    max_height: int = MC_PAGE_MAX_HEIGHT_PX,
) -> Report:
    issues = _text_issues(text)
    lines = text.splitlines()
    pages = paginate(lines, max_chars, max_width, max_height)

    over_chars = [i + 1 for i, page in enumerate(pages) if len(page) >= max_chars]
    if over_chars:
        issues.append(Issue(
            "error", "page-too-many-chars",
            f"{len(over_chars)} page(s) reach the {max_chars}-char hard limit (first: page {over_chars[0]}).",
        ))

    wide_lines = [i + 1 for i, line in enumerate(lines) if text_width(line) > max_width]
    if wide_lines:
        issues.append(Issue(
            "warning", "line-too-wide",
            f"{len(wide_lines)} line(s) exceed {max_width}px and will be word/char-split across pages (first: line {wide_lines[0]}).",
        ))

    chapters = find_chapters(lines)
    plan = build_split_plan(pages, pages_per_book)
    return Report(issues, len(pages), len(plan), chapters, plan)


def wrap_for_sign(text: str, max_width: int = MC_SIGN_LINE_WIDTH_PX) -> list[str]:
    """Greedy word wrap matching how the addon fills sign lines."""
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = word if not current else current + " " + word
        if not current or text_width(candidate) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def validate_group_name(group: str) -> list[str]:
    """Warnings for a group name that won't fit the addon's 4-line group sign."""
    if not group:
        return []
    lines = wrap_for_sign(group)
    if len(lines) > MC_SIGN_LINES:
        return [f"group name needs {len(lines)} sign lines (max {MC_SIGN_LINES}); the addon drops the overflow"]
    return []


def validate_path_component(name: str, label: str = "name") -> list[str]:
    """Portability problems with a file/folder name (Windows is the strictest)."""
    problems = []
    if not name:
        return [f"{label} is empty"]
    if any(ch in name for ch in '<>:"/\\|?*'):
        problems.append(f"{label} contains a character not allowed on Windows: {name!r}")
    if name != name.strip():
        problems.append(f"{label} has leading/trailing whitespace: {name!r}")
    if name.endswith("."):
        problems.append(f"{label} ends with a dot: {name!r}")
    if name.split(".")[0].lower() in _WINDOWS_RESERVED:
        problems.append(f"{label} uses a reserved Windows name: {name!r}")
    return problems


def format_report(report: Report) -> list[str]:
    """Human-readable summary lines for the console."""
    lines = [f"~{report.pages} Minecraft page(s) -> {report.parts} book part(s)"]
    for issue in report.errors:
        lines.append(f"ERROR [{issue.code}] {issue.message}")
    for issue in report.warnings:
        lines.append(f"warning [{issue.code}] {issue.message}")
    if report.parts > 1:
        for part in report.split_plan:
            where = f"pages {part.start_page}-{part.end_page}"
            chapter = f" starts with '{part.chapters[0]}'" if part.chapters else ""
            lines.append(f"  part {part.number}: {where}{chapter}{' (chapter-aligned cut)' if part.cut_at_chapter else ''}")
    return lines
