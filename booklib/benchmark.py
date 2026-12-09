"""Reusable benchmarking helpers for the performance work (see benchmarks/bench.py)."""
import hashlib
import json
import resource
import sys
import time
from pathlib import Path


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def peak_rss_mb() -> float:
    """Process peak resident memory in MiB (ru_maxrss is KiB on Linux, bytes on macOS)."""
    usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return usage / (1024 * 1024) if sys.platform == "darwin" else usage / 1024


def benchmark_text(text: str, repeats: int = 3) -> dict:
    """Time clean + validate; returns best-of-N timings and a golden digest."""
    import pdfcon as conv

    clean_times, validate_times = [], []
    digest = ""
    pages = parts = 0
    for _ in range(max(1, repeats)):
        start = time.perf_counter()
        final = conv.limit_blank_lines(conv.clean_text(text), max_blank=1)
        clean_times.append(time.perf_counter() - start)

        start = time.perf_counter()
        report = conv.validate_text(final)
        validate_times.append(time.perf_counter() - start)

        digest = sha256_text(final)
        pages, parts = report.pages, report.parts

    return {
        "chars": len(text),
        "sha256": digest,
        "pages": pages,
        "parts": parts,
        "clean_s": min(clean_times),
        "validate_s": min(validate_times),
        "total_s": min(clean_times) + min(validate_times),
        "repeats": repeats,
    }


def benchmark_pdf(path: Path, backend: str = "pdfium") -> dict:
    """Time one PDF extraction (no writes) and record its golden digest."""
    import pdfcon as conv

    path = Path(path)
    original = conv.EXTRACTOR
    conv.EXTRACTOR = backend
    try:
        start = time.perf_counter()
        text = conv.pdf_to_text(path)
        seconds = time.perf_counter() - start
    finally:
        conv.EXTRACTOR = original

    return {
        "file": path.name,
        "bytes": path.stat().st_size,
        "backend": backend,
        "seconds": seconds,
        "chars": len(text),
        "sha256": sha256_text(text),
    }


def save_results(path: Path, results: dict) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(results, indent=2), encoding="utf-8")
    tmp.replace(path)
    return path


def load_results(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def compare_records(old: dict, new: dict) -> list[tuple]:
    """Hash mismatches between two result sets, keyed by (backend, file)."""
    mismatches = []
    old_pdfs = {(r.get("backend"), r.get("file")): r.get("sha256") for r in old.get("pdfs", [])}
    for record in new.get("pdfs", []):
        key = (record.get("backend"), record.get("file"))
        if key in old_pdfs and old_pdfs[key] != record.get("sha256"):
            mismatches.append((key, old_pdfs[key], record.get("sha256")))

    old_texts = {r.get("file"): r.get("sha256") for r in old.get("texts", [])}
    for record in new.get("texts", []):
        key = ("text", record.get("file"))
        if record.get("file") in old_texts and old_texts[record["file"]] != record.get("sha256"):
            mismatches.append((key, old_texts[record["file"]], record.get("sha256")))
    return mismatches
