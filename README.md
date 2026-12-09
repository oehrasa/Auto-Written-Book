<div align="center">
  <!-- Logo and Title -->
  <img src="https://github.com/user-attachments/assets/9a6e544d-2256-4dd9-9ad7-69bc04ab32c7" alt="logo" width="30%"/>
  <h1>AutoWrittenBook</h1>
  <p>oeh Yuri rom-com books writer</p>
</div>

**Jump to:** [Usage](#usage) · [Submitting books](#submitting-a-book-to-the-ashurbanipal-library) · [Dependencies](#dependencies)

[![PyPI](https://img.shields.io/pypi/v/auto-written-book.svg)](https://pypi.org/project/auto-written-book/)
[![Python versions](https://img.shields.io/pypi/pyversions/auto-written-book.svg)](https://pypi.org/project/auto-written-book/)
[![tests](https://github.com/oehrasa/Auto-Written-Book/actions/workflows/tests.yml/badge.svg)](https://github.com/oehrasa/Auto-Written-Book/actions/workflows/tests.yml)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)

## Installation
- Make sure to have python installed/configured !
- Open up terminal

- Clone this repository

    ```
    git clone https://github.com/oehrasa/Auto-Written-Book
    ```

- Change directory to Auto-Written-Book

    ```
    cd Auto-Written-Book
    ```
- Create input folder

    ```
    mkdir input_folder
    ```

 - Install the necessary library

    ```
    pip install -r requirements.txt
    ```

 - Or install the project as a package (this provides the `awb` command):

    ```
    pip install -e .                 # from this checkout
    pip install "auto-written-book[tui]"   # once published on PyPI
    ```

    Optional extras: `[tui]` for the Textual interface, `[ocr]` for the
    tesseract OCR fallback.

# Usage
1. put our .pdf files into input_folder we created earlier
2. run it using `python pdfcon.py` or just use VsCode built-in 
3. happy happy

Everything is also available through the `awb` umbrella CLI:

```
python awb.py pdf                     # convert input_folder PDFs
python awb.py gutenberg               # search/download Project Gutenberg
python awb.py import book.epub        # import EPUB/Markdown/TXT into the library
python awb.py library list            # inspect/rename/renumber/delete library books
python awb.py queue add gutenberg 158 # persistent, resumable import queue
python awb.py health --network        # check deps, paths, data repo, mirror
python awb.py config init             # write a commented config.toml
python awb.py tui                    # interactive terminal UI
```

To pull public-domain books from Project Gutenberg:

```
python gutenberg_scraper.py
```

It is fully interactive by default, and can also run unattended:

```
python gutenberg_scraper.py --query "jane austen" --pick 1,2 --base Austen --group Classics --no-publish
```

`Backfill_gutenberg_metadata.py` retrofits title/author metadata onto older
Gutenberg downloads.

Settings live in `config.toml` (repo-local or per-user; see
`python awb.py config path`). Relative paths resolve against the config file,
and `~`, `$VAR` and `%VAR%` are expanded, so the same file works on Linux and
Windows.

## Tests

```
python -m unittest discover -s tests
```

Performance notes and the benchmark harness are documented in
[BENCHMARKS.md](BENCHMARKS.md) (`python benchmarks/bench.py`).

## Submitting a book to the Ashurbanipal library

> This is the section you were looking for. The same rules also live in
> [CONTRIBUTING.md](CONTRIBUTING.md) and in Ashurbanipal's own README.

The public library lives in the
[Ashurbanipal](https://github.com/oehrasa/Ashurbanipal) repo. Submissions are
PR-only and, for now, accepted from **Project Gutenberg** only.

```
awb submit --gutenberg-id 158
# or with text you already have
awb submit --gutenberg-id 158 --file pg158.txt
```

The tool verifies the ID, checks the text, and opens a PR against Ashurbanipal's
`staging` branch. It never touches `index.json` or `main`; a maintainer reviews
and publishes it.

Accepted: works that are public domain in the US (or CC0/CC-BY).
Not accepted: fan translations, in-copyright works, publisher freebies,
binaries, archives, HTML/JS, or script/workflow changes. One book per PR.

## Dependencies
| Library | Version |
|---|---|
| Python | ≥ 3.10 |
| rich | ≥ 13.0.0 |
| pdfplumber | ≥ 0.9.0 |
| pypdf | ≥ 5.0.0 (PyPDF2 still works as a fallback) |
| pypdfium2 | ≥ 4.0.0 (fast extraction backend) |
| pytesseract | ≥ 0.3.10 (optional OCR; needs the tesseract binary) |
| textual | ≥ 5.0 (TUI) |
| tomli | only on Python 3.10 |

> [!IMPORTANT]
>
> if you're using the python file alone, you still have create the input_folder

## Contributing

Open an [issue](https://github.com/oehrasa/Auto-Written-Book/issues) or submit a pull request.
See [CONTRIBUTING.md](CONTRIBUTING.md) for the submission and safety rules.

## License

[GNU GPLv3](LICENSE) - Free to fork and modify.

## Talk
>Ask a question or make a discussions with me on discord : oeh4233