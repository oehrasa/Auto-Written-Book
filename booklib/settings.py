"""Cross-platform configuration loading.

Precedence (highest wins):
  1. an explicit ``--config PATH``
  2. environment variables (``ASHURBANIPAL_REPO``, ``AWB_*``)
  3. repo-local ``./config.toml``
  4. the per-user config file (see :func:`user_config_path`)
  5. built-in defaults

Path values support ``~``, ``$VAR``/``${VAR}`` and ``%VAR%`` expansion, and
relative values are resolved against the directory of the file that defined
them (so a config file behaves the same no matter where you run it from).
"""
import copy
import os
import re
import sys
from pathlib import Path

try:
    import tomllib
except ImportError:  # Python 3.10
    import tomli as tomllib

REPO_ROOT = Path(__file__).resolve().parent.parent


def _is_windows() -> bool:
    return os.name == "nt"


def _is_macos() -> bool:
    return sys.platform == "darwin"


def user_config_dir() -> Path:
    """Per-user config directory, following each platform's convention."""
    if _is_windows():
        base = os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming"
        return Path(base) / "awb"
    if _is_macos():
        return Path.home() / "Library" / "Application Support" / "awb"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    return (Path(xdg) if xdg else Path.home() / ".config") / "awb"


def user_config_path() -> Path:
    return user_config_dir() / "config.toml"


def user_cache_dir() -> Path:
    if _is_windows():
        base = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
        return Path(base) / "awb" / "cache"
    if _is_macos():
        return Path.home() / "Library" / "Caches" / "awb"
    xdg = os.environ.get("XDG_CACHE_HOME")
    return (Path(xdg) if xdg else Path.home() / ".cache") / "awb"


def default_minecraft_books() -> Path:
    """The addon's default local import folder inside the Minecraft dir."""
    if _is_windows():
        base = os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming"
        return Path(base) / ".minecraft" / "AutoBookshelf" / "books"
    if _is_macos():
        return Path.home() / "Library" / "Application Support" / "minecraft" / "AutoBookshelf" / "books"
    return Path.home() / ".minecraft" / "AutoBookshelf" / "books"


def default_data_repo(candidates=None) -> Path:
    """Locate the Ashurbanipal clone: sibling folder first, then the home dir."""
    if candidates is None:
        candidates = [REPO_ROOT.parent / "Ashurbanipal", Path.home() / "Ashurbanipal"]
    paths = [Path(candidate) for candidate in candidates]
    for path in paths:
        if (path / ".git").exists():
            return path.resolve()
    return paths[0].resolve()


def _defaults() -> dict:
    return {
        "paths": {
            "input_folder": REPO_ROOT / "input_folder",
            "data_repo": default_data_repo(),
            "minecraft_books": default_minecraft_books(),
            "catalog_cache": REPO_ROOT / "pg_catalog_cache.csv",
            "catalog_db": REPO_ROOT / "pg_catalog.sqlite",
            "state_dir": user_cache_dir(),
        },
        "limits": {
            "max_base_name": 22,
            "max_group_name": 60,
            "pages_per_book": 100,
            "page_max_chars": 1024,
            "page_max_width_px": 114,
            "page_max_height_px": 128,
        },
        "gutenberg": {
            "mirror_host": "gutenberg.pglaf.org",
        },
        "submission": {
            "repo": "oehrasa/Ashurbanipal",
            "base_branch": "staging",
        },
        "cache": {
            "raw_ttl_days": 30,
            "raw_max_mb": 2048,
        },
    }


def _expand_vars(value: str) -> str:
    def replace_percent(match):
        return os.environ.get(match.group(1), match.group(0))

    # %VAR% is Windows-style; os.path.expandvars handles it on Windows but
    # not on POSIX, so do it ourselves for both platforms.
    value = re.sub(r"%([^%]+)%", replace_percent, value)
    return os.path.expandvars(os.path.expanduser(value))


def resolve_path(value, base: Path) -> Path:
    path = Path(_expand_vars(str(value)))
    if not path.is_absolute():
        path = base / path
    return path.resolve()


def _normalize_paths(section: dict, base: Path) -> dict:
    return {key: resolve_path(value, base) for key, value in section.items()}


def _read_toml(path: Path) -> dict:
    if not path or not path.exists():
        return {}
    with path.open("rb") as f:
        data = tomllib.load(f)
    if "paths" in data and isinstance(data["paths"], dict):
        data["paths"] = _normalize_paths(data["paths"], path.parent)
    return data


def _deep_merge(base: dict, override: dict) -> dict:
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


_ENV_MAP = {
    "ASHURBANIPAL_REPO": ("paths", "data_repo"),
    "AWB_INPUT_FOLDER": ("paths", "input_folder"),
    "AWB_DATA_REPO": ("paths", "data_repo"),
    "AWB_MINECRAFT_BOOKS": ("paths", "minecraft_books"),
    "AWB_CATALOG_CACHE": ("paths", "catalog_cache"),
    "AWB_CATALOG_DB": ("paths", "catalog_db"),
    "AWB_STATE_DIR": ("paths", "state_dir"),
    "AWB_MAX_BASE_NAME": ("limits", "max_base_name"),
    "AWB_MAX_GROUP_NAME": ("limits", "max_group_name"),
    "AWB_PAGES_PER_BOOK": ("limits", "pages_per_book"),
    "AWB_MIRROR_HOST": ("gutenberg", "mirror_host"),
    "AWB_SUBMISSION_REPO": ("submission", "repo"),
    "AWB_SUBMISSION_BRANCH": ("submission", "base_branch"),
}


def _env_overrides() -> dict:
    data: dict = {}
    for env_name, (section, key) in _ENV_MAP.items():
        if env_name not in os.environ:
            continue
        raw = os.environ[env_name]
        if section == "paths":
            value = resolve_path(raw, Path.cwd())
        elif isinstance(_defaults()[section][key], int):
            value = int(raw)
        else:
            value = raw
        data.setdefault(section, {})[key] = value
    return data


def load_config(config_path=None) -> dict:
    """Merge every configuration layer into one dict."""
    merged = copy.deepcopy(_defaults())

    if config_path is None:
        config_path = os.environ.get("AWB_CONFIG")

    layers = [user_config_path(), REPO_ROOT / "config.toml"]
    if config_path:
        layers.append(Path(_expand_vars(str(config_path))).resolve())
    for path in layers:
        _deep_merge(merged, _read_toml(path))

    _deep_merge(merged, _env_overrides())
    return merged


def get(config: dict, dotted: str, default=None):
    """``get(cfg, "limits.max_base_name")`` convenience accessor."""
    node = config
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


CONFIG_TEMPLATE = """\
# Auto-Written-Book configuration.
# Precedence: --config > env (ASHURBANIPAL_REPO, AWB_*) > ./config.toml >
# user config > built-in defaults. Relative paths resolve against this file.

[paths]
# Windows: C:/Users/you/Documents/Auto-Written-Book/input_folder
# Linux:   ~/Documents/Auto-Written-Book/input_folder
input_folder = "input_folder"
# Where the Ashurbanipal clone lives (the published library).
# Windows: C:/Users/you/Documents/Ashurbanipal
data_repo = "../Ashurbanipal"
# Local import folder used by the in-game addon.
# Windows: %APPDATA%/.minecraft/AutoBookshelf/books
# Linux:   ~/.minecraft/AutoBookshelf/books
minecraft_books = "~/.minecraft/AutoBookshelf/books"
catalog_cache = "pg_catalog_cache.csv"
catalog_db = "pg_catalog.sqlite"
# Queue/backups/cache. Defaults to the platform cache dir.
# state_dir = "~/.cache/awb"

[limits]
max_base_name = 22
max_group_name = 60
pages_per_book = 100
page_max_chars = 1024
page_max_width_px = 114
page_max_height_px = 128

[gutenberg]
mirror_host = "gutenberg.pglaf.org"

[submission]
repo = "oehrasa/Ashurbanipal"
base_branch = "staging"

[cache]
# Raw Gutenberg downloads (gzipped, keyed by ID + URL).
raw_ttl_days = 30
raw_max_mb = 2048
"""


def write_default_config(path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(CONFIG_TEMPLATE, encoding="utf-8", newline="\n")
    return path
