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

## Rust/PyO3 (second stage)

Same kernel, implemented in Rust with PyO3 and built with maturin.

| Metric | Pure Python | Rust/PyO3 | Speedup |
|---|---|---|---|
| `wrap_line` kernel (114 px) | 0.322 s | 0.048 s | **6.7×** |
| `wrap_line` kernel (57 px) | 0.343 s | 0.054 s | 6.4× |
| `validate_text` (integrated) | 0.527 s | 0.282 s | **1.87×** |
| clean + validate | 0.901 s | 0.649 s | **1.39×** |

0 mismatches, identical final hash. (Absolute seconds vary between runs; the
ratios are the meaningful part.)

## Decision: do not integrate

The agreed gate was a **≥2× end-to-end** win.

- Cython: kernel 6.8×, validate 2.06×, pipeline **1.47×**.
- Rust/PyO3: kernel 6.7×, validate 1.87×, pipeline **1.39×**.

Rust is **not faster than Cython** for this kernel; both hit the same ceiling
because the remaining time is Python orchestration (pagination, split planning,
report building) around the wrapping. The full conversion is also dominated by
PDF extraction and network I/O, so the real-world gain is smaller still.
Neither implementation clears the gate, while both add a per-platform wheel
matrix and a fallback path.

Keep the pure-Python implementation. Revisit only if the validator becomes a
much larger share of runtime (e.g. a batch mode validating thousands of books
with no extraction).

## Reproduce

```bash
cd benchmarks/native
../../.venv/bin/python setup.py build_ext --inplace
../../.venv/bin/python bench_native.py /path/to/book.txt
```
