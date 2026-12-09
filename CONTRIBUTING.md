# Contributing

Thanks for helping! Two ways to contribute: code to this repo, or books to the
[Ashurbanipal](https://github.com/oehrasa/Ashurbanipal) library.

## Development setup

```bash
git clone https://github.com/oehrasa/Auto-Written-Book
cd Auto-Written-Book
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Requirements: Python 3.10+, `git`, and optionally `curl` (Gutendex) and
`tesseract` (OCR).

## Tests and lint

```bash
python -m unittest discover -s tests
ruff check .
```

CI runs both on Linux and Windows for Python 3.10 and 3.12, so keep tests
platform-independent (use `pathlib`, never hardcode `/` or `\`).

## Submitting a book to the library

Submissions are **PR-only** and currently **Project Gutenberg only**.

```bash
awb submit --gutenberg-id 158
# or with raw text you already have
awb submit --gutenberg-id 158 --file pg158.txt
```

That validates the text and writes `submissions/<id>/raw.txt` +
`submission.json` into your Ashurbanipal clone, then prints (or, with `--pr`,
runs) the branch/commit/push/PR commands. PRs target **`staging`**, never
`main`. A maintainer verifies provenance, cleans the text and publishes it.

Please don't submit: fan translations, in-copyright works, publisher
freebies, binaries, archives, HTML/JS, or changes to `index.json`, workflows
or scripts. One book per PR. By submitting you dedicate the text to
CC0-1.0 and confirm you have the right to do so.

## Safety model (short version)

Untrusted input (the PR) is validated but never trusted into `index.json`;
only the maintainer's publish step writes to `main`. Raw text stays on the
`staging` branch, which GitHub Pages does not serve. The CI validator runs
with a read-only token, no secrets, and never executes contributor code.

## Releasing to PyPI

The distribution name is `auto-written-book` (confirmed free on PyPI as of
this writing). Bump `version` in `pyproject.toml`, then:

```bash
pip install build twine
python -m build
twine check dist/*
twine upload dist/*      # needs a PyPI API token
```

## Code style

- Match the surrounding style; keep platform-specific code behind
  `pathlib`/`os.name` checks.
- New behavior needs a test. GUI changes need a Textual Pilot test.
- Keep `pdfcon.py`'s facade exports working: other scripts do
  `import pdfcon as conv`.
