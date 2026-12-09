"""Environment checks used by ``awb health``."""
import importlib.util
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from . import config


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    required: bool = True


def check_python() -> Check:
    ok = sys.version_info >= (3, 10)
    return Check("python>=3.10", ok, sys.version.split()[0])


def check_module(name: str, required: bool = True) -> Check:
    ok = importlib.util.find_spec(name) is not None
    return Check(f"python:{name}", ok, "installed" if ok else "missing", required)


def check_executable(name: str, required: bool = False, why: str = "") -> Check:
    path = shutil.which(name)
    detail = path or "not found"
    if not path and why:
        detail += f" ({why})"
    return Check(f"bin:{name}", path is not None, detail, required)


def check_data_repo(path: Path | None = None) -> Check:
    path = Path(path or config.DATA_REPO_DIR)
    if not path.exists():
        return Check("data-repo", False, f"{path} does not exist")
    if not (path / ".git").exists():
        return Check("data-repo", False, f"{path} is not a git repository")
    try:
        result = subprocess.run(
            ["git", "-C", str(path), "remote", "get-url", "origin"],
            capture_output=True, text=True, timeout=10,
        )
    except Exception as e:
        return Check("data-repo", False, f"git failed: {e}")
    remote = result.stdout.strip()
    return Check("data-repo", bool(remote), remote or "no origin remote configured")


def check_input_folder() -> Check:
    path = config.input_folder
    if path.exists():
        ok = path.is_dir() and os.access(path, os.W_OK)
        return Check("input-folder", ok, f"{path} ({'writable' if ok else 'not writable'})")
    parent = path.parent
    ok = parent.exists() and os.access(parent, os.W_OK)
    return Check("input-folder", ok, f"{path} missing (will be created)" if ok else f"{path} and its parent are missing")


def check_catalog() -> Check:
    for path in (config.CATALOG_DB_PATH, config.CATALOG_CACHE_PATH):
        if path.exists():
            return Check("catalog", True, f"{path} present", required=False)
    return Check("catalog", False, "not cached yet (will download on first search)", required=False)


def check_config_file() -> Check:
    path = config.user_config_path()
    if path.exists():
        return Check("config", True, str(path), required=False)
    return Check("config", True, f"{path} (using defaults)", required=False)


def check_network(host: str | None = None) -> Check:
    host = host or config.MIRROR_HOST
    try:
        result = subprocess.run(
            ["curl", "-sS", "-I", "-m", "10", f"https://{host}/"],
            capture_output=True, text=True, timeout=15,
        )
    except FileNotFoundError:
        return Check("network", False, "curl not installed", required=False)
    except Exception as e:
        return Check("network", False, str(e), required=False)
    ok = result.returncode == 0
    return Check("network", ok, f"https://{host}/ {'reachable' if ok else 'unreachable'}", required=False)


def run_checks(network: bool = False) -> list[Check]:
    checks = [
        check_python(),
        check_module("rich"),
        check_module("pdfplumber"),
        check_module("pypdf"),
        check_module("pypdfium2", required=False),
        check_module("textual", required=False),
        check_module("pytesseract", required=False),
        check_executable("git", required=True),
        check_executable("curl", required=False, why="Gutendex requests"),
        check_executable("tesseract", required=False, why="OCR fallback"),
        check_config_file(),
        check_data_repo(),
        check_input_folder(),
        check_catalog(),
    ]
    if network:
        checks.append(check_network())
    return checks


def print_checks(checks: list[Check]) -> None:
    from rich.table import Table

    from .ui import console

    table = Table(title="Auto-Written-Book health")
    table.add_column("Check")
    table.add_column("Status")
    table.add_column("Detail")
    for check in checks:
        status = "[green]ok[/green]" if check.ok else ("[red]FAIL[/red]" if check.required else "[yellow]warn[/yellow]")
        table.add_row(check.name, status, check.detail)
    console.print(table)


def exit_code(checks: list[Check]) -> int:
    return 0 if all(c.ok for c in checks if c.required) else 1
