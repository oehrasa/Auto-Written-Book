#!/usr/bin/env python3
"""Validate ``submissions/`` bundles. Used by Ashurbanipal CI.

Deploy alongside ``submission_rules.py`` (from this repo's ``booklib/``) in
the data repo's ``tools/`` folder, or run it from a checkout of this repo.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_validator():
    try:
        sys.path.insert(0, str(ROOT))
        from booklib.submission_rules import validate_submission_dir
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from submission_rules import validate_submission_dir
    return validate_submission_dir


def find_submission_dirs() -> list[Path]:
    root = ROOT / "submissions"
    if not root.exists():
        return []
    return sorted(path for path in root.iterdir() if path.is_dir())


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    validate = _load_validator()
    directories = [Path(arg) for arg in argv] or find_submission_dirs()
    if not directories:
        print("No submission folders to validate.")
        return 0

    failed = 0
    for directory in directories:
        problems = validate(directory)
        if problems:
            failed += 1
            print(f"FAIL {directory}")
            for problem in problems:
                print(f"  - {problem}")
        else:
            print(f"ok   {directory}")
    print(f"\n{len(directories) - failed}/{len(directories)} submission(s) valid.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
