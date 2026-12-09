"""Paths, remote-library settings and shared limits."""
import os
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent.parent
input_folder = SCRIPT_DIR / "input_folder"

# Titles end up as folder names and as Minecraft book titles, which are
# capped at 32 characters. Keep a shorter budget so "Base V12P" still fits.
MAX_BASE_NAME = 22
SAVED_LIST_PATH = SCRIPT_DIR / "Saved_list.txt"

# Downstream BookImporter turns each .txt into Minecraft written books:
# 100 pages per book, ~255 characters per page. These drive the preview
# printed after each conversion; the actual split happens in the addon.
MC_PAGES_PER_BOOK = 100
MC_CHARS_PER_PAGE = 255

# --- Remote library (GitHub Pages) settings ---------------------------------
GITHUB_USER = "oehrasa"
GITHUB_REPO = "Ashurbanipal"
GITHUB_BRANCH = "main"
GITHUB_PAGES_BASE = f"https://{GITHUB_USER}.github.io/{GITHUB_REPO}"
DATA_REPO_DIR = Path(os.environ.get("ASHURBANIPAL_REPO", SCRIPT_DIR.parent / "Ashurbanipal")).resolve()
MANIFEST_PATH = DATA_REPO_DIR / "index.json"
