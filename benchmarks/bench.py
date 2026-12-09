#!/usr/bin/env python3
"""Phase 0 benchmark harness.

Examples:
  python benchmarks/bench.py --limit 15 --backends pdfium
  python benchmarks/bench.py --limit 3 --backends plumber,pdfium
  python benchmarks/bench.py --text-file /tmp/book.txt --compare benchmarks/results/baseline.json
  python benchmarks/bench.py --limit 8 --backends pdfium --workers 4
"""
import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from booklib import benchmark, parallel  # noqa: E402


def find_pdfs(corpus: Path, limit: int) -> list[Path]:
    pdfs = sorted(Path(corpus).rglob("*.pdf"))
    return pdfs[:limit] if limit else pdfs


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark extraction and text processing.")
    parser.add_argument("--corpus", default=str(ROOT / "input_folder"), help="folder to search for PDFs")
    parser.add_argument("--limit", type=int, default=15, help="max PDFs (0 = all)")
    parser.add_argument("--backends", default="pdfium", help="comma-separated: pdfium,plumber")
    parser.add_argument("--workers", type=int, default=1, help="also time a parallel extraction pass with N workers")
    parser.add_argument("--text-file", action="append", default=[], help="benchmark clean+validate on this text file")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--json-out", help="write results here")
    parser.add_argument("--compare", help="compare golden hashes against an earlier results file")
    args = parser.parse_args(argv)

    backends = [b.strip() for b in args.backends.split(",") if b.strip()]
    pdfs = find_pdfs(Path(args.corpus), args.limit)
    results = {"generated": time.strftime("%Y-%m-%d %H:%M:%S"), "pdfs": [], "texts": []}

    for backend in backends:
        for pdf in pdfs:
            record = benchmark.benchmark_pdf(pdf, backend)
            results["pdfs"].append(record)
            print(f"[{backend:<7}] {record['file'][:52]:<52} {record['seconds']:7.2f}s {record['chars']:>9,} chars")

    if args.workers > 1 and pdfs:
        start = time.perf_counter()
        texts = parallel.extract_many(pdfs, workers=args.workers, backend=backends[0])
        results["parallel"] = {
            "workers": args.workers,
            "files": len(texts),
            "seconds": time.perf_counter() - start,
            "empty": sum(1 for text in texts.values() if not text),
        }
        print(f"[parallel x{args.workers}] {results['parallel']['seconds']:.2f}s for {len(texts)} file(s)")

    for text_file in args.text_file:
        text = Path(text_file).read_text(encoding="utf-8")
        record = benchmark.benchmark_text(text, repeats=args.repeats)
        record["file"] = Path(text_file).name
        results["texts"].append(record)
        print(
            f"[text] {record['file']}: clean {record['clean_s']:.3f}s  validate {record['validate_s']:.3f}s  "
            f"pages={record['pages']} parts={record['parts']} sha={record['sha256'][:12]}"
        )

    results["peak_rss_mb"] = round(benchmark.peak_rss_mb(), 1)
    print(f"peak RSS: {results['peak_rss_mb']} MiB")

    if args.json_out:
        benchmark.save_results(Path(args.json_out), results)
        print(f"saved {args.json_out}")

    if args.compare:
        old = benchmark.load_results(Path(args.compare))
        mismatches = benchmark.compare_records(old, results)
        print(f"compare {args.compare}: {len(mismatches)} hash mismatch(es)")
        for key, old_hash, new_hash in mismatches:
            print(f"  MISMATCH {key}: {old_hash} != {new_hash}")
        return 1 if mismatches else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
