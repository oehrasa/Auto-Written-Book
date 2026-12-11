"""Prepare, validate and promote library submissions.

A submission is a small, reviewable bundle::

    submissions/<id>/raw.txt
    submissions/<id>/submission.json

Raw text only goes to the ``staging`` branch. The trusted publish step
(``promote_submission``) verifies provenance, cleans the text and writes the
final ``Group/Base VnP.txt`` into the library on ``main``.
"""
import json
import re
import subprocess
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

from . import config, submission_rules
from .manifest import atomic_write_text, next_volume_number, write_book_metadata
from .naming import suggest_base_name
from .text_clean import clean_text, derive_group_name, limit_blank_lines, remove_gutenberg_boilerplate

PROVENANCE_THRESHOLD = 0.98
DEFAULT_BASIS = "Published before 1929 (or otherwise public domain in the United States)."


class SubmissionError(RuntimeError):
    pass


def submissions_root(repo_root: Path | None = None) -> Path:
    return Path(repo_root or config.DATA_REPO_DIR) / "submissions"


def fetch_raw_gutenberg(gutenberg_id: str, use_cache: bool = True) -> str:
    import gutenberg_scraper as gs

    return gs.download_text_trying_candidates(gs.catalog_url_candidates(str(gutenberg_id)), use_cache=use_cache)


def _fetch_raw_fresh(gutenberg_id: str) -> str:
    """Provenance checks must not be satisfied by a stale local cache."""
    return fetch_raw_gutenberg(gutenberg_id, use_cache=False)


def _read_raw_file(path: Path) -> str:
    import gutenberg_scraper as gs

    return gs._decode(Path(path).read_bytes())


def build_metadata(gutenberg_id: str, raw_bytes: bytes, license: str = "public-domain-us",
                   basis: str = DEFAULT_BASIS, note: str = "") -> dict:
    metadata = {
        "schema_version": submission_rules.SCHEMA_VERSION,
        "source": "gutenberg",
        "source_id": str(gutenberg_id),
        "source_url": f"https://www.gutenberg.org/ebooks/{gutenberg_id}",
        "license": license,
        "public_domain_basis": basis,
        "attestation": True,
        "content_sha256": submission_rules.sha256_bytes(raw_bytes),
    }
    if note:
        metadata["note"] = note
    return metadata


def prepare_submission(
    gutenberg_id: str,
    raw_file: Path | None = None,
    note: str = "",
    repo_root: Path | None = None,
) -> Path:
    """Write and validate a submission bundle; returns its directory."""
    gutenberg_id = str(gutenberg_id).strip()
    if not gutenberg_id.isdigit():
        raise SubmissionError("a numeric Gutenberg ID is required")

    raw_text = _read_raw_file(raw_file) if raw_file else fetch_raw_gutenberg(gutenberg_id)
    # Normalize line endings first: the library is LF-only, and a CRLF file
    # (e.g. saved on Windows) would otherwise trip the control-character check.
    raw_text = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    raw_bytes = raw_text.encode("utf-8")
    metadata = build_metadata(gutenberg_id, raw_bytes, note=note)

    root = submissions_root(repo_root)
    if not root.parent.exists():
        raise SubmissionError(f"data repo not found at {root.parent}; clone Ashurbanipal first")
    name = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]
    directory = root / name
    directory.mkdir(parents=True, exist_ok=False)
    (directory / "raw.txt").write_bytes(raw_bytes)
    atomic_write_text(directory / "submission.json", json.dumps(metadata, indent=2, ensure_ascii=False) + "\n")

    problems = submission_rules.validate_submission_dir(directory)
    if problems:
        raise SubmissionError("\n".join(problems))
    return directory


def find_submissions(repo_root: Path | None = None) -> list[Path]:
    root = submissions_root(repo_root)
    if not root.exists():
        return []
    return sorted(
        path for path in root.iterdir()
        if path.is_dir() and (path / "submission.json").exists()
    )


def _normalize_for_compare(text: str) -> str:
    text = remove_gutenberg_boilerplate(text or "")
    return re.sub(r"\s+", " ", text).strip().lower()


def verify_provenance(gutenberg_id: str, raw_text: str, fetch=None,
                      threshold: float = PROVENANCE_THRESHOLD) -> tuple[bool, float]:
    """Compare submitted text with the canonical Gutenberg download."""
    fetch = fetch or _fetch_raw_fresh
    canonical = fetch(str(gutenberg_id))
    score = SequenceMatcher(
        None,
        _normalize_for_compare(raw_text),
        _normalize_for_compare(canonical),
    ).ratio()
    return score >= threshold, score


def promote_submission(
    directory: Path,
    repo_root: Path | None = None,
    group: str | None = None,
    base: str | None = None,
    verify: bool = True,
    fetch=None,
    keep_staging: bool = False,
) -> Path:
    """Turn a validated submission into a cleaned library book."""
    directory = Path(directory)
    problems = submission_rules.validate_submission_dir(directory)
    if problems:
        raise SubmissionError("\n".join(problems))

    metadata, raw = submission_rules.load_submission(directory)
    gutenberg_id = str(metadata["source_id"])
    raw_text = raw.decode("utf-8")

    if verify:
        ok, score = verify_provenance(gutenberg_id, raw_text, fetch=fetch)
        if not ok:
            raise SubmissionError(f"provenance check failed for #{gutenberg_id} (similarity {score:.3f} < {PROVENANCE_THRESHOLD})")

    title = f"Gutenberg #{gutenberg_id}"
    author = None
    try:
        import gutenberg_scraper as gs

        info = gs.catalog_lookup_by_id(gutenberg_id)
        if info:
            title = info.get("title") or title
            author = ", ".join(a.get("name", "?") for a in info.get("authors", [])) or None
    except Exception:
        pass

    final_text = limit_blank_lines(clean_text(raw_text), max_blank=1)
    group = group or derive_group_name(title)
    base = base or suggest_base_name(title, author or "", group)

    repo_root = Path(repo_root or config.DATA_REPO_DIR)
    output_dir = repo_root / group
    output_dir.mkdir(parents=True, exist_ok=True)
    volume = next_volume_number(output_dir, base)
    target = output_dir / f"{base} V{volume}P.txt"

    from .dedupe import text_hash

    atomic_write_text(target, final_text)
    write_book_metadata(target, {
        "source": "gutenberg",
        "gutenberg_id": gutenberg_id,
        "title": title,
        "author": author,
        "source_url": metadata.get("source_url"),
        "license": metadata.get("license"),
        "raw_sha256": metadata.get("content_sha256"),
        "content_sha256": text_hash(final_text),
    })

    if not keep_staging:
        import shutil

        shutil.rmtree(directory)
    return target


# --- pull request helpers ---------------------------------------------------
@dataclass
class PrPlan:
    branch: str
    commands: list[list[str]]
    existing_pr_url: str | None = None


def branch_name(directory: Path) -> str:
    return f"submission/{Path(directory).name}"


def pr_title(directory: Path) -> str:
    metadata, _ = submission_rules.load_submission(directory)
    return f"[Submission] Gutenberg #{metadata['source_id']}"


def pr_body(directory: Path) -> str:
    metadata, raw = submission_rules.load_submission(directory)
    return (
        f"Gutenberg ID: #{metadata['source_id']}\n"
        f"Source: {metadata['source_url']}\n"
        f"License: {metadata['license']}\n"
        f"Public-domain basis: {metadata['public_domain_basis']}\n"
        f"Raw size: {len(raw)} bytes\n"
        f"SHA-256: {metadata['content_sha256']}\n\n"
        f"Submission folder: `{Path(directory).name}`\n"
    )


def _origin_owner(repo_root: Path, runner=subprocess.run) -> str | None:
    try:
        url = runner(
            ["git", "-C", str(repo_root), "remote", "get-url", "origin"],
            capture_output=True, text=True, timeout=10, check=True,
        ).stdout.strip()
    except Exception:
        return None
    match = re.search(r"[:/]([^/:]+)/[^/]+(?:\.git)?$", url)
    return match.group(1) if match else None


def _github_login(runner=subprocess.run) -> str | None:
    try:
        result = runner(
            ["gh", "api", "user", "-q", ".login"],
            capture_output=True, text=True, timeout=15,
        )
    except Exception:
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def check_fork(repo_root: Path, repo: str | None = None, runner=subprocess.run) -> tuple[bool, str]:
    """Make sure ``origin`` is the contributor's fork, not the upstream repo."""
    repo = repo or config.SUBMISSION_REPO
    upstream_owner = repo.split("/")[0]
    origin_owner = _origin_owner(repo_root, runner)
    if origin_owner is None:
        return False, f"no 'origin' remote in {repo_root}; clone your fork of {repo} first"

    login = _github_login(runner)
    if login is None:
        return False, "could not determine your GitHub login; run 'gh auth login' first"

    if origin_owner.lower() != login.lower():
        if origin_owner.lower() == upstream_owner.lower():
            return False, (
                f"'origin' is the upstream {repo}, not your fork. Fork it first:\n"
                f"  gh repo fork {repo} --clone --remote"
            )
        return False, f"'origin' is {origin_owner}, but you are {login}; point origin at your fork"
    return True, ""


def _branch_exists(repo_root: Path, branch: str, runner=subprocess.run) -> bool:
    result = runner(
        ["git", "-C", str(repo_root), "rev-parse", "--verify", "--quiet", branch],
        capture_output=True, text=True, timeout=30,
    )
    return result.returncode == 0


def pr_commands(directory: Path, repo: str | None = None, base_branch: str | None = None,
                branch_exists: bool = False) -> list[list[str]]:
    directory = Path(directory)
    repo_root = directory.parent.parent
    repo = repo or config.SUBMISSION_REPO
    base_branch = base_branch or config.SUBMISSION_BASE_BRANCH
    branch = branch_name(directory)
    relative = directory.relative_to(repo_root)
    owner = _origin_owner(repo_root)

    if branch_exists:
        commands = [["git", "-C", str(repo_root), "checkout", branch]]
    else:
        commands = [
            ["git", "-C", str(repo_root), "checkout", base_branch],
            ["git", "-C", str(repo_root), "checkout", "-b", branch],
        ]
    commands += [
        ["git", "-C", str(repo_root), "add", str(relative)],
        ["git", "-C", str(repo_root), "commit", "-s", "-m", pr_title(directory)],
        ["git", "-C", str(repo_root), "push", "-u", "origin", branch],
    ]
    create = ["gh", "pr", "create", "--repo", repo, "--base", base_branch,
              "--title", pr_title(directory), "--body", pr_body(directory)]
    if owner:
        create += ["--head", f"{owner}:{branch}"]
    commands.append(create)
    return commands


def _run(command: list[str], runner=subprocess.run):
    result = runner(command, capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        output = (result.stderr or result.stdout or "").strip()
        raise SubmissionError(f"command failed ({result.returncode}): {' '.join(command)}\n{output}")
    return result


def _existing_pr_url(repo: str, branch: str, owner: str | None = None, runner=subprocess.run) -> str | None:
    head = f"{owner}:{branch}" if owner else branch
    try:
        result = runner(
            ["gh", "pr", "list", "--repo", repo, "--head", head, "--json", "url", "-q", ".[0].url"],
            capture_output=True, text=True, timeout=60,
        )
    except Exception:
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def open_pr(directory: Path, repo: str | None = None, base_branch: str | None = None,
            confirm: bool = False, runner=subprocess.run) -> PrPlan:
    """Plan the PR commands, and run them only when ``confirm`` is true.

    Safe to rerun: an existing branch is checked out (not recreated), a no-op
    commit is tolerated, and an already-open PR is reported instead of failing.
    """
    directory = Path(directory)
    repo_root = directory.parent.parent
    repo = repo or config.SUBMISSION_REPO
    base_branch = base_branch or config.SUBMISSION_BASE_BRANCH
    branch = branch_name(directory)
    branch_exists = _branch_exists(repo_root, branch, runner)

    if not confirm:
        return PrPlan(branch, pr_commands(directory, repo, base_branch, branch_exists))

    ok, message = check_fork(repo_root, repo, runner)
    if not ok:
        raise SubmissionError(message)

    if branch_exists:
        _run(["git", "-C", str(repo_root), "checkout", branch], runner)
    else:
        _run(["git", "-C", str(repo_root), "checkout", base_branch], runner)
        _run(["git", "-C", str(repo_root), "checkout", "-b", branch], runner)

    relative = directory.relative_to(repo_root)
    _run(["git", "-C", str(repo_root), "add", str(relative)], runner)

    commit = runner(
        ["git", "-C", str(repo_root), "commit", "-s", "-m", pr_title(directory)],
        capture_output=True, text=True, timeout=120,
    )
    if commit.returncode != 0 and "nothing to commit" not in (commit.stdout + commit.stderr).lower():
        raise SubmissionError(f"git commit failed: {(commit.stderr or commit.stdout).strip()}")

    _run(["git", "-C", str(repo_root), "push", "-u", "origin", branch], runner)

    owner = _origin_owner(repo_root, runner)
    existing = _existing_pr_url(repo, branch, owner, runner)
    if existing:
        return PrPlan(branch, [], existing_pr_url=existing)

    create = ["gh", "pr", "create", "--repo", repo, "--base", base_branch,
              "--title", pr_title(directory), "--body", pr_body(directory)]
    if owner:
        create += ["--head", f"{owner}:{branch}"]
    _run(create, runner)
    return PrPlan(branch, [create], existing_pr_url=_existing_pr_url(repo, branch, owner, runner))
