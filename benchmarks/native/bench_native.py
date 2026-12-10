"""Microbenchmark: pure-Python wrap_line vs the Cython kernel.

    python benchmarks/native/bench_native.py [text-file]
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from booklib import validate  # noqa: E402
from booklib.text_clean import clean_text, limit_blank_lines  # noqa: E402

import _native  # noqa: E402


def best_time(func, lines, width, repeats=5):
    best = float("inf")
    for _ in range(repeats):
        start = time.perf_counter()
        for line in lines:
            func(line, width)
        best = min(best, time.perf_counter() - start)
    return best


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    text_file = Path(argv[0]) if argv else Path("/tmp/opencode/emma_raw.txt")
    text = limit_blank_lines(clean_text(text_file.read_text(encoding="utf-8")), max_blank=1)
    lines = text.splitlines()

    for width in (57, 114):
        python_time = best_time(validate.wrap_line, lines, width)
        cython_time = best_time(_native.wrap_line, lines, width)
        mismatches = sum(1 for line in lines if validate.wrap_line(line, width) != _native.wrap_line(line, width))
        print(
            f"width={width:>3}  lines={len(lines):>6}  python={python_time:.3f}s  "
            f"cython={cython_time:.3f}s  speedup={python_time / cython_time:.1f}x  mismatches={mismatches}"
        )

    # End-to-end effect on the real pipeline (clean + validate).
    from unittest.mock import patch

    from booklib import benchmark

    original = text_file.read_text(encoding="utf-8")
    pure = benchmark.benchmark_text(original, repeats=3)
    with patch.object(validate, "wrap_line", _native.wrap_line):
        native = benchmark.benchmark_text(original, repeats=3)
    print(
        f"\npipeline  python: clean={pure['clean_s']:.3f}s validate={pure['validate_s']:.3f}s total={pure['total_s']:.3f}s\n"
        f"pipeline  cython: clean={native['clean_s']:.3f}s validate={native['validate_s']:.3f}s total={native['total_s']:.3f}s\n"
        f"validate speedup={pure['validate_s'] / native['validate_s']:.2f}x  "
        f"overall speedup={pure['total_s'] / native['total_s']:.2f}x  hash_match={pure['sha256'] == native['sha256']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
