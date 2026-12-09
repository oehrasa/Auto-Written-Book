"""Minecraft-oriented naming and size estimates."""
import math
import re

from .config import MAX_BASE_NAME, MC_CHARS_PER_PAGE, MC_PAGES_PER_BOOK


def safe_base_name(name: str) -> str:
    """Make a base name safe as a folder/file name and fit the title budget."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return name[:MAX_BASE_NAME]

def estimate_minecraft_pages(text: str, chars_per_page: int = MC_CHARS_PER_PAGE) -> int:
    if not text:
        return 0
    return math.ceil(len(text) / max(1, chars_per_page))

def estimate_minecraft_parts(text: str) -> tuple[int, int]:
    """(pages, book parts) estimate for the downstream 100-pages-per-book split."""
    pages = estimate_minecraft_pages(text)
    parts = math.ceil(pages / MC_PAGES_PER_BOOK) if pages else 0
    return pages, parts
