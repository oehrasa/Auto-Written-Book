"""Paths, remote-library settings and shared limits.

Values come from :mod:`booklib.settings` (config files + environment), but
keep their historical names so the rest of the codebase and ``pdfcon``'s
facade keep working unchanged.
"""
from .settings import load_config, REPO_ROOT, user_config_path

CONFIG = load_config()

SCRIPT_DIR = REPO_ROOT
input_folder = CONFIG["paths"]["input_folder"]

# Titles end up as folder names and as Minecraft book titles, which are
# capped at 32 characters. Keep a shorter budget so "Base V100P-100" still
# fits: 22 + len(" V100P") + len("-100") == 32.
MAX_BASE_NAME = CONFIG["limits"]["max_base_name"]
# Group names are also written onto a 4-line sign (90 px per line), so keep
# them short enough to fit rather than letting the sign writer drop words.
MAX_GROUP_NAME = CONFIG["limits"]["max_group_name"]
SAVED_LIST_PATH = SCRIPT_DIR / "Saved_list.txt"

# Downstream BookImporter turns each .txt into Minecraft written books.
MC_PAGES_PER_BOOK = CONFIG["limits"]["pages_per_book"]

# Approximate visual capacity, used only for the "~N pages" preview.
MC_CHARS_PER_PAGE = 255

# Hard limits mirrored from the addon's BookPages.java. The font-metric
# checks here are approximations (Python has no Minecraft font), but the
# character cap is exact.
MC_PAGE_MAX_CHARS = CONFIG["limits"]["page_max_chars"]
MC_PAGE_MAX_WIDTH_PX = CONFIG["limits"]["page_max_width_px"]
MC_PAGE_MAX_HEIGHT_PX = CONFIG["limits"]["page_max_height_px"]
MC_LINE_HEIGHT_PX = 9  # default Minecraft font line height
MC_SIGN_LINE_WIDTH_PX = 90
MC_SIGN_LINES = 4

# Runtime state (queue, backups, caches) lives outside the published library.
STATE_DIR = CONFIG["paths"]["state_dir"]
MINECRAFT_BOOKS = CONFIG["paths"]["minecraft_books"]
CATALOG_CACHE_PATH = CONFIG["paths"]["catalog_cache"]
CATALOG_DB_PATH = CONFIG["paths"]["catalog_db"]
MIRROR_HOST = CONFIG["gutenberg"]["mirror_host"]

# --- Remote library (GitHub Pages) settings ---------------------------------
GITHUB_USER = "oehrasa"
GITHUB_REPO = "Ashurbanipal"
GITHUB_BRANCH = "main"
GITHUB_PAGES_BASE = f"https://{GITHUB_USER}.github.io/{GITHUB_REPO}"
DATA_REPO_DIR = CONFIG["paths"]["data_repo"]
MANIFEST_PATH = DATA_REPO_DIR / "index.json"

SUBMISSION_REPO = CONFIG["submission"]["repo"]
SUBMISSION_BASE_BRANCH = CONFIG["submission"]["base_branch"]

RAW_CACHE_TTL_DAYS = CONFIG["cache"]["raw_ttl_days"]
RAW_CACHE_MAX_MB = CONFIG["cache"]["raw_max_mb"]

__all__ = [
    "CONFIG", "SCRIPT_DIR", "input_folder", "MAX_BASE_NAME", "MAX_GROUP_NAME",
    "SAVED_LIST_PATH", "MC_PAGES_PER_BOOK", "MC_CHARS_PER_PAGE",
    "MC_PAGE_MAX_CHARS", "MC_PAGE_MAX_WIDTH_PX", "MC_PAGE_MAX_HEIGHT_PX",
    "MC_LINE_HEIGHT_PX", "MC_SIGN_LINE_WIDTH_PX", "MC_SIGN_LINES",
    "STATE_DIR", "MINECRAFT_BOOKS", "CATALOG_CACHE_PATH", "CATALOG_DB_PATH",
    "MIRROR_HOST", "GITHUB_USER", "GITHUB_REPO", "GITHUB_BRANCH",
    "GITHUB_PAGES_BASE", "DATA_REPO_DIR", "MANIFEST_PATH",
    "SUBMISSION_REPO", "SUBMISSION_BASE_BRANCH", "user_config_path",
    "RAW_CACHE_TTL_DAYS", "RAW_CACHE_MAX_MB",
]
