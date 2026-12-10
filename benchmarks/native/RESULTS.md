# Native extension experiment: `booklib/validate.py`

Branch: `experiment/native-ext` (not merged)
Corpus: ~900 K-character cleaned Project Gutenberg book, 16,238 lines.

## Results

| Metric | Pure Python | Cython kernel | Speedup |
|---|---|---|---|
| `wrap_line` kernel (114 px) | 0.243 s | 0.036 s | **6.8×** |
| `wrap_line` kernel (57 px) | 0.277 s | 0.042 s | 6.5× |
| `validate_text` (integrated) | 0.424 s | 0.206 s | **2.06×** |
| clean + validate | 0.699 s | 0.476 s | **1.47×** |

Output equivalence: **0 mismatches** across all 16,238 lines, and the final
golden SHA-256 is identical with and without the native kernel.

## Decision: do not integrate

The agreed gate was a **≥2× end-to-end** win. Cython delivers 2.06× on
validation but only **1.47×** on the text pipeline, and the full conversion is
dominated by PDF extraction and network I/O, so the real-world gain is smaller
still.

Rust/PyO3 would not change the verdict: native wrapping is already only
~0.04 s of the remaining 0.206 s, so even a zero-cost kernel caps validation at
~0.16 s (~2.6×) and the text pipeline at ~1.6×. That is below the gate, while
adding maturin plus a per-platform wheel matrix.

Keep the pure-Python implementation. Revisit only if the validator becomes a
much larger share of runtime (e.g. a batch mode validating thousands of books
with no extraction).

## Reproduce

```bash
cd benchmarks/native
../../.venv/bin/python setup.py build_ext --inplace
../../.venv/bin/python bench_native.py /path/to/book.txt
```
