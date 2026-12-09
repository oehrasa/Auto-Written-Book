"""Paths, remote-library settings and shared limits."""
import os
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent.parent
input_folder = SCRIPT_DIR / "input_folder"

# Titles end up as folder names and as Minecraft book titles, which are
# capped at 32 characters. Keep a shorter budget so "Base V100P-100" still
# fits: 22 + len(" V100P") + len("-100") == 32.
MAX_BASE_NAME = 22
# Group names are also written onto a 4-line sign (90 px per line), so keep
# them short enough to fit rather than letting the sign writer drop words.
MAX_GROUP_NAME = 60
SAVED_LIST_PATH = SCRIPT_DIR / "Saved_list.txt"

# Downstream BookImporter turns each .txt into Minecraft written books.
MC_PAGES_PER_BOOK = 100

# Approximate visual capacity, used only for the "~N pages" preview.
MC_CHARS_PER_PAGE = 255

# Hard limits mirrored from the addon's BookPages.java. The font-metric
# checks here are approximations (Python has no Minecraft font), but the
# character cap is exact.
MC_PAGE_MAX_CHARS = 1024
MC_PAGE_MAX_WIDTH_PX = 114
MC_PAGE_MAX_HEIGHT_PX = 128
MC_LINE_HEIGHT_PX = 9  # default Minecraft font line height
MC_SIGN_LINE_WIDTH_PX = 90
MC_SIGN_LINES = 4

# --- Remote library (GitHub Pages) settings ---------------------------------
GITHUB_USER = "oehrasa"
GITHUB_REPO = "Ashurbanipal"
GITHUB_BRANCH = "main"
GITHUB_PAGES_BASE = f"https://{GITHUB_USER}.github.io/{GITHUB_REPO}"
DATA_REPO_DIR = Path(os.environ.get("ASHURBANIPAL_REPO", SCRIPT_DIR.parent / "Ashurbanipal")).resolve()
MANIFEST_PATH = DATA_REPO_DIR / "index.json"
