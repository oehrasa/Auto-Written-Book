"""Ordered process-pool helpers for batch conversion."""
import os
from concurrent.futures import ProcessPoolExecutor


def default_workers() -> int:
    return max(1, min(4, os.cpu_count() or 1))


def map_ordered(func, items, workers: int | None = None) -> list:
    """``list(map(func, items))`` across processes, preserving input order."""
    items = list(items)
    workers = workers or default_workers()
    if workers <= 1 or len(items) <= 1:
        return [func(item) for item in items]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(func, items))


def _extract_worker(args):
    path, extractor, password, ocr_enabled, enable_decoding = args
    import pdfcon

    pdfcon.EXTRACTOR = extractor
    pdfcon.PDF_PASSWORD = password
    pdfcon.OCR_ENABLED = ocr_enabled
    pdfcon.ENABLE_DECODING = enable_decoding
    pdfcon.QUIET = True
    try:
        return path, pdfcon.pdf_to_text(path), None
    except Exception as e:  # noqa: BLE001 - report any failure per file
        return path, "", f"{type(e).__name__}: {e}"


def extract_many(pdfs, workers: int | None = None, backend: str | None = None,
                 password: str | None = None, ocr_enabled: bool | None = None,
                 enable_decoding: bool | None = None) -> dict:
    """Extract text from many PDFs in parallel; returns ``{path: text}``.

    A failed file maps to an empty string (the error is logged) so one bad PDF
    doesn't abort the batch.
    """
    import pdfcon

    pdfs = list(pdfs)
    workers = workers or default_workers()
    if workers <= 1 or len(pdfs) <= 1:
        return {path: pdfcon.pdf_to_text(path) for path in pdfs}

    jobs = [
        (
            path,
            backend or pdfcon.EXTRACTOR,
            password if password is not None else pdfcon.PDF_PASSWORD,
            pdfcon.OCR_ENABLED if ocr_enabled is None else ocr_enabled,
            pdfcon.ENABLE_DECODING if enable_decoding is None else enable_decoding,
        )
        for path in pdfs
    ]
    results = {}
    for path, text, error in map_ordered(_extract_worker, jobs, workers):
        if error:
            pdfcon.console.log(f"[dim dark_red]{path.name}: {error}[/dim dark_red]")
            text = ""
        results[path] = text
    return results
