# Performance notes (Phase 0–1)

Indicative numbers from a Linux/Python 3.12 machine. Treat them as ratios, not
absolute values; rerun the harness on your hardware with the commands below.

Corpus: 15 PDFs from `input_folder/`, plus the ~900 K-character cleaned text of
a Project Gutenberg book for the text pipeline.

## Text pipeline (900 K chars)

| Step | Before | After | Speedup |
|---|---|---|---|
| `clean_text` | 0.277 s | 0.262 s | ~1.1× |
| `validate_text` | **1.547 s** | **0.401 s** | **~3.9×** |
| Output | 3,792 pages / 48 parts | identical | golden hash `9f0a19eb…` unchanged |

What changed in `validate_text`: ASCII width lookups became a table lookup with
cached widths for other characters, `wrap_line` accumulates width incrementally
instead of re-measuring the growing line (was O(n²)), and the control/bidi scan is
a regex + `str.count` pass instead of a per-character Python loop.

Equivalence is enforced by `tests/test_validate_equivalence.py`, which compares
the optimized wrapping against a copy of the old implementation on randomized
input.

## Extraction

| Path | Time |
|---|---|
| pdfplumber backend | 2.50 s on an 85 KiB PDF |
| pypdfium2 backend | **0.14 s** on the same PDF (~18×) |
| OCR gating fix | one 95 K-char PDF went **5.34 s → 0.23 s** by not rendering pages when tesseract is missing |

## Parallel extraction (opt-in: `AWB_WORKERS=4`)

8 PDFs, pypdfium2 backend: ~7.5 s sequential → **5.7 s** with 4 workers
(~1.3×). Gains are modest for fast extraction on small files because of process
startup and I/O; they should be larger for the slower pdfplumber backend or big
batches.

## Phase 2 decision

**Not justified yet.** After Phase 0–1 most remaining time is network/disk I/O,
and the validator is down to ~0.4 s per book. A native extension (Cython, then
Rust/PyO3) should only be attempted if a fresh profile shows one function at
>50% of CPU after these changes.

## Reproduce

```bash
python benchmarks/bench.py --limit 15 --backends pdfium \
  --text-file /path/to/book.txt --json-out benchmarks/results/run.json

python benchmarks/bench.py --limit 8 --backends pdfium --workers 4
```

`benchmarks/results/` is git-ignored; commit only summaries like this file.
