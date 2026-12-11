"""Commit and push the data repo to GitHub."""
import subprocess
import time
from pathlib import Path

from .config import GITHUB_BRANCH
from .manifest import build_manifest, write_manifest
from .ui import console


def git_publish(repo_root: Path):
    """Commits and pushes the new/changed .txt files and index.json. Best-effort -- prints and continues on failure."""
    try:
        subprocess.run(["git", "-C", str(repo_root), "add", "-A"], check=True)
        commit_msg = f"Add/update books ({time.strftime('%Y-%m-%d %H:%M:%S')})"
        result = subprocess.run(["git", "-C", str(repo_root), "commit", "-m", commit_msg], capture_output=True, text=True)
        if result.returncode != 0 and "nothing to commit" not in result.stdout.lower():
            console.log(f"[dim yellow]git commit:[/dim yellow] {result.stdout.strip()} {result.stderr.strip()}")
            return
        push_result = subprocess.run(
            ["git", "-C", str(repo_root), "push", "origin", GITHUB_BRANCH],
            capture_output=True, text=True,
        )
        if push_result.returncode != 0:
            stderr = push_result.stderr.strip()
            console.log(f"[dim dark_red]git push failed in[/dim dark_red] [underline]{repo_root}[/underline]:")
            console.log(f"[dim]{stderr}[/dim]")
            if "rejected" in stderr.lower() or "fetch first" in stderr.lower() or "non-fast-forward" in stderr.lower():
                console.log(
                    "[bold yellow]The remote has commits you don't have locally.[/bold yellow] "
                    f"Your commit is safe, run these in [underline]{repo_root}[/underline] (not wherever this script's code lives):"
                )
                console.log(f"[dim]  git -C {repo_root} pull origin {GITHUB_BRANCH}[/dim]")
                console.log(f"[dim]  git -C {repo_root} push origin {GITHUB_BRANCH}[/dim]")
                console.log(
                    "[dim]If that pull conflicts on index.json, take either side (it's fully regenerated anyway), "
                    "commit, then re-run this script's manifest build/publish step before pushing again.[/dim]"
                )
            return
        console.log("[#aae965]Pushed to GitHub.[/#aae965] Pages will redeploy in a minute or two.")
    except FileNotFoundError:
        console.log("[dim dark_red]git is not installed or not on path.  push manually.[/dim dark_red]")
    except subprocess.CalledProcessError as e:
        console.log(f"[dim dark_red]git command failed in[/dim dark_red] [underline]{repo_root}[/underline]: {e}")

def publish_to_github(repo_root: Path):
    entries = build_manifest(repo_root)
    write_manifest(entries)

    choice = console.input("[#b5e3fb]Commit and push to GitHub now?[/#b5e3fb] ([bold #71bc18]Y[/bold #71bc18]/[#ffdb4f]N[/#ffdb4f]): ").strip().lower()
    if choice == "y":
        git_publish(repo_root)
    else:
        console.log("[dim bright_black]Skipped push -- run git add/commit/push manually when ready.[/dim bright_black]")


def repo_status(repo_root: Path, runner=None) -> dict:
    """Small, display-oriented git snapshot (branch + changed paths)."""
    runner = runner or subprocess.run
    repo_root = Path(repo_root)
    branch = ""
    changed: list[str] = []
    try:
        branch_result = runner(
            ["git", "-C", str(repo_root), "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True, timeout=30,
        )
        branch = branch_result.stdout.strip() if branch_result.returncode == 0 else ""
        status = runner(
            ["git", "-C", str(repo_root), "status", "--porcelain=v1", "-z"],
            capture_output=True, text=True, timeout=30,
        )
        if status.returncode == 0:
            changed = [part for part in status.stdout.split("\0") if part.strip()]
    except Exception:
        pass
    return {"branch": branch, "dirty": bool(changed), "changed": changed, "count": len(changed)}


def restore_worktree(repo_root: Path, runner=None) -> dict:
    """Discard uncommitted tracked changes/deletions (``git restore --worktree .``).

    Untracked files are left alone. Returns before/after status snapshots.
    """
    runner = runner or subprocess.run
    repo_root = Path(repo_root)
    before = repo_status(repo_root, runner)
    _run_git(["git", "-C", str(repo_root), "restore", "--worktree", "."], runner)
    after = repo_status(repo_root, runner)
    return {"before": before, "after": after}


def _run_git(command: list[str], runner):
    result = runner(command, capture_output=True, text=True, timeout=300)
    if result.returncode != 0:
        raise RuntimeError(
            f"git failed ({result.returncode}): {' '.join(command)}\n"
            f"{(result.stderr or result.stdout or '').strip()}"
        )
    return result


def current_branch(repo_root: Path, runner=None) -> str:
    runner = runner or subprocess.run
    result = runner(
        ["git", "-C", str(repo_root), "rev-parse", "--abbrev-ref", "HEAD"],
        capture_output=True, text=True, timeout=30,
    )
    if result.returncode != 0:
        raise RuntimeError(f"could not read the current branch: {result.stderr.strip()}")
    return result.stdout.strip()


def commit_paths(repo_root: Path, paths, message: str, push: bool = False,
                 branch: str | None = None, runner=None) -> dict:
    """Stage only ``paths``, commit them, and optionally push.

    Returns ``{"committed": bool, "pushed": bool, "branch": str}``.
    """
    runner = runner or subprocess.run
    repo_root = Path(repo_root)
    for path in paths:
        _run_git(["git", "-C", str(repo_root), "add", "-A", str(path)], runner)

    commit = runner(
        ["git", "-C", str(repo_root), "commit", "-m", message],
        capture_output=True, text=True, timeout=300,
    )
    committed = True
    if commit.returncode != 0:
        combined = (commit.stdout + commit.stderr).lower()
        if "nothing to commit" in combined or "no changes added" in combined:
            committed = False
        else:
            raise RuntimeError(f"git commit failed: {(commit.stderr or commit.stdout).strip()}")

    branch = branch or current_branch(repo_root, runner)
    pushed = False
    if push:
        _run_git(["git", "-C", str(repo_root), "push", "origin", branch], runner)
        pushed = True
    return {"committed": committed, "pushed": pushed, "branch": branch}


def promote(repo_root: Path, source: str = "staging", target: str = "main",
            push: bool = True, allow_dirty: bool = False, runner=None) -> dict:
    """Merge ``origin/<source>`` into ``<target>`` and optionally push it."""
    runner = runner or subprocess.run
    repo_root = Path(repo_root)
    if source == target:
        raise ValueError("source and target branches are the same")

    status = runner(
        ["git", "-C", str(repo_root), "status", "--porcelain"],
        capture_output=True, text=True, timeout=60,
    )
    if status.returncode != 0:
        raise RuntimeError(f"not a git repository: {repo_root}")
    if status.stdout.strip() and not allow_dirty:
        raise RuntimeError("working tree is dirty; commit or stash first (or pass allow_dirty)")

    _run_git(["git", "-C", str(repo_root), "fetch", "origin"], runner)
    _run_git(["git", "-C", str(repo_root), "checkout", target], runner)
    _run_git(["git", "-C", str(repo_root), "pull", "--ff-only", "origin", target], runner)

    merge = runner(
        ["git", "-C", str(repo_root), "merge", "--no-edit", f"origin/{source}"],
        capture_output=True, text=True, timeout=300,
    )
    if merge.returncode != 0:
        raise RuntimeError(
            f"merge failed (resolve conflicts, then rerun):\n{(merge.stderr or merge.stdout).strip()}"
        )

    result = {"merged": f"origin/{source} -> {target}", "pushed": False}
    if push:
        _run_git(["git", "-C", str(repo_root), "push", "origin", target], runner)
        result["pushed"] = True
    return result
