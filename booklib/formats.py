"""Import/export helpers for EPUB, Markdown and plain text."""
import posixpath
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path

from defusedxml import ElementTree

SUPPORTED_IMPORT_SUFFIXES = {".txt", ".md", ".markdown", ".epub"}

# Guard against malicious/huge EPUBs (zip bombs, runaway chapters).
_MAX_EPUB_ENTRY_BYTES = 20 * 1024 * 1024
_MAX_EPUB_TOTAL_BYTES = 100 * 1024 * 1024

_BLOCK_TAGS = {
    "p", "div", "br", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr",
    "section", "article", "blockquote", "pre", "table", "ul", "ol",
}
_SKIP_TAGS = {"script", "style", "head"}


class _HtmlTextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP_TAGS:
            self._skip += 1
        elif tag in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag):
        if tag in _SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
        elif tag in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self._parts.append(data)

    def text(self) -> str:
        raw = "".join(self._parts)
        lines = [" ".join(line.split()) for line in raw.splitlines()]
        text = "\n".join(lines)
        return re.sub(r"\n{3,}", "\n\n", text).strip()


def html_to_text(html: str) -> str:
    parser = _HtmlTextExtractor()
    parser.feed(html)
    parser.close()
    return parser.text()


def epub_to_text(path: Path) -> str:
    """Extract the spine-ordered text of an EPUB."""
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        if "META-INF/container.xml" not in names:
            raise ValueError(f"{path.name} is not a valid EPUB (no container.xml)")

        total = 0
        for info in archive.infolist():
            total += info.file_size
            if info.file_size > _MAX_EPUB_ENTRY_BYTES or total > _MAX_EPUB_TOTAL_BYTES:
                raise ValueError(f"{path.name} is too large or looks like a zip bomb")

        container = ElementTree.fromstring(archive.read("META-INF/container.xml"))
        rootfile = next((el for el in container.iter() if el.tag.endswith("rootfile")), None)
        if rootfile is None or not rootfile.get("full-path"):
            raise ValueError(f"{path.name}: no package document in container.xml")
        opf_path = rootfile.get("full-path")

        opf = ElementTree.fromstring(archive.read(opf_path))
        base_dir = posixpath.dirname(opf_path)
        manifest = {
            el.get("id"): el.get("href")
            for el in opf.iter()
            if el.tag.endswith("item") and el.get("id") and el.get("href")
        }
        spine = [el.get("idref") for el in opf.iter() if el.tag.endswith("itemref")]

        chunks = []
        for idref in spine:
            href = manifest.get(idref)
            if not href:
                continue
            full_path = posixpath.normpath(posixpath.join(base_dir, href))
            if full_path not in names:
                continue
            html = archive.read(full_path).decode("utf-8", "replace")
            text = html_to_text(html)
            if text:
                chunks.append(text)
    return "\n\n".join(chunks)


def markdown_to_text(markdown: str) -> str:
    text = re.sub(r"^[ \t]*```.*$", "", markdown or "", flags=re.MULTILINE)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)          # images
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)       # links -> label
    text = re.sub(r"^#{1,6}\s*", "", text, flags=re.MULTILINE)  # headings
    text = re.sub(r"(\*\*|__|~~|`)", "", text)                 # emphasis/code
    text = re.sub(r"(?<!\w)[*_](?=\S)|(?<=\S)[*_](?!\w)", "", text)
    text = re.sub(r"^\s*[-*+]\s+", "", text, flags=re.MULTILINE)  # bullets
    text = re.sub(r"^\s*\d+\.\s+", "", text, flags=re.MULTILINE)  # ordered lists
    text = re.sub(r"^\s*>\s?", "", text, flags=re.MULTILINE)      # quotes
    text = re.sub(r"^[-*_]{3,}\s*$", "", text, flags=re.MULTILINE)  # rules
    return normalize_text(text)


def normalize_text(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"


def text_to_markdown(text: str) -> str:
    paragraphs = re.split(r"\n\s*\n", (text or "").strip())
    return "\n\n".join(p.strip() for p in paragraphs if p.strip()) + "\n"


def import_text(path: Path) -> str:
    """Read a supported source file as plain text."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".epub":
        return normalize_text(epub_to_text(path))
    if suffix in (".md", ".markdown"):
        return normalize_text(markdown_to_text(path.read_text(encoding="utf-8", errors="replace")))
    if suffix == ".txt":
        return normalize_text(path.read_text(encoding="utf-8", errors="replace"))
    if suffix == ".pdf":
        raise ValueError("PDF input goes through the pdf command, not import")
    raise ValueError(f"unsupported file type: {suffix or path.name}")


def export_text(text: str, path: Path, fmt: str | None = None) -> Path:
    """Write text as .txt or .md (format inferred from the suffix)."""
    path = Path(path)
    fmt = (fmt or path.suffix.lstrip(".")).lower()
    if fmt in ("md", "markdown"):
        path.write_text(text_to_markdown(text), encoding="utf-8", newline="\n")
    elif fmt in ("txt", "text"):
        path.write_text(normalize_text(text), encoding="utf-8", newline="\n")
    else:
        raise ValueError(f"unsupported export format: {fmt}")
    return path
