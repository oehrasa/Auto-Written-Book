"""Regression tests for the pdfcon / gutenberg_scraper pipeline.

Run from the repo root with:  python -m unittest discover -s tests
These never touch the network -- catalog/search helpers are fed local data.
"""
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pdfcon as conv  # noqa: E402
import gutenberg_scraper as gs  # noqa: E402


class GluedWordTests(unittest.TestCase):
    def test_preserves_decimals_and_abbreviations(self):
        for text in (
            "Value is 3.14 exactly",
            "See U.S.A. and e.g. this",
            "Cost 1,000 dollars",
            "chapter 2.5 applies",
        ):
            self.assertEqual(conv.fix_glued_words(text), text)

    def test_splits_real_camel_case(self):
        self.assertEqual(conv.fix_glued_words("helloWorld"), "hello World")

    def test_does_not_split_common_suffixes_or_brands(self):
        self.assertEqual(conv.fix_glued_words("somethingElse"), "somethingElse")
        self.assertEqual(conv.fix_glued_words("iPhone and eBay"), "iPhone and eBay")


class BrokenTextTests(unittest.TestCase):
    def test_normal_prose_is_not_broken(self):
        text = "The iPhone was released in 2007. McDonald's and eBay are companies. " * 3
        self.assertFalse(conv.is_text_broken(text))

    def test_glued_lowercase_is_broken(self):
        self.assertTrue(conv.is_text_broken("thequickbrownfoxjumpsoverthelazydog" * 5))

    def test_short_text_is_never_broken(self):
        self.assertFalse(conv.is_text_broken("hi"))


class VolumeNumberingTests(unittest.TestCase):
    def test_empty_folder_starts_at_one(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(conv.next_volume_number(Path(d), "Base"), 1)

    def test_gap_does_not_cause_collision(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            for v in (1, 3):
                (folder / f"Base V{v}P.txt").write_text("x")
            self.assertEqual(conv.next_volume_number(folder, "Base"), 4)

    def test_other_base_names_are_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            (folder / "Other V9P.txt").write_text("x")
            self.assertEqual(conv.next_volume_number(folder, "Base"), 1)


class CleaningTests(unittest.TestCase):
    def test_gutenberg_boilerplate_removed(self):
        text = (
            "header junk\n"
            "*** START OF THE PROJECT GUTENBERG EBOOK TEST ***\n"
            "Chapter 1\n\nHello world\n"
            "*** END OF THE PROJECT GUTENBERG EBOOK TEST ***\n"
            "license junk"
        )
        cleaned = conv.clean_text(text)
        self.assertIn("Hello world", cleaned)
        self.assertNotIn("header junk", cleaned)
        self.assertNotIn("license junk", cleaned)

    def test_leftover_mentions_detected(self):
        self.assertEqual(conv.find_leftover_gutenberg_mentions("Produced by Project Gutenberg"), ["Produced by Project Gutenberg"])
        self.assertEqual(conv.find_leftover_gutenberg_mentions("clean text"), [])

    def test_limit_blank_lines(self):
        self.assertEqual(conv.limit_blank_lines("a\n\n\n\nb"), "a\n\nb")

    def test_derive_group_name_drops_volume(self):
        self.assertEqual(conv.derive_group_name("Overlord Volume 04 - The Lizardman Heroes"), "Overlord The Lizardman Heroes")

    def test_derive_group_name_optional_cap(self):
        self.assertEqual(conv.derive_group_name("Alpha Beta Gamma Delta", max_len=15), "Alpha Beta")
        self.assertEqual(conv.derive_group_name("Alpha Beta Gamma Delta"), "Alpha Beta Gamma Delta")


class AtomicWriteTests(unittest.TestCase):
    def test_writes_and_leaves_no_tmp_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "out.txt"
            conv.atomic_write_text(path, "hello")
            self.assertEqual(path.read_text(), "hello")
            self.assertFalse(list(Path(d).glob("*.tmp")))

    def test_metadata_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "Book V1P.txt"
            path.write_text("x")
            conv.write_book_metadata(path, {"title": "T", "author": "A", "empty": None})
            self.assertEqual(conv.read_book_metadata(path), {"title": "T", "author": "A"})

    def test_metadata_strings_collapse_to_one_line(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "Book V1P.txt"
            path.write_text("x")
            conv.write_book_metadata(path, {"title": "Line one\nLine two", "author": "  A   B "})
            self.assertEqual(conv.read_book_metadata(path), {"title": "Line one Line two", "author": "A B"})
            # Existing sidecars are sanitized on read too.
            meta_path = conv.metadata_path_for(path)
            meta_path.write_text('{"title": "old\\nvalue"}', encoding="utf-8")
            self.assertEqual(conv.read_book_metadata(path)["title"], "old value")


class ScraperHelperTests(unittest.TestCase):
    def test_decode_cp1252(self):
        raw = "\u201cSmart\u201d \u2013 dash".encode("cp1252")
        self.assertEqual(gs._decode(raw), "\u201cSmart\u201d \u2013 dash")

    def test_decode_strips_bom(self):
        self.assertEqual(gs._decode(b"\xef\xbb\xbfhello"), "hello")

    def test_looks_like_book_text(self):
        self.assertFalse(gs.looks_like_book_text("<html><body>404</body></html>"))
        self.assertFalse(gs.looks_like_book_text("short"))
        self.assertTrue(gs.looks_like_book_text("Chapter One\n" + "It was a dark night. " * 20))

    def test_transient_error_classification(self):
        not_found = urllib.error.HTTPError("http://x", 404, "nope", None, None)
        unavailable = urllib.error.HTTPError("http://x", 503, "busy", None, None)
        self.assertFalse(gs._is_transient_error(not_found))
        self.assertTrue(gs._is_transient_error(unavailable))
        self.assertTrue(gs._is_transient_error(urllib.error.URLError("down")))

    def test_catalog_search_and_filter(self):
        csv_text = (
            "Text#,Type,Title,Authors\n"
            '1,Text,Emma,Austen, Jane\n'
            '2,Text,Sense and Sensibility,Austen, Jane\n'
            '3,Sound,Emma Audiobook,Austen, Jane\n'
            '4,Text,Frankenstein,Shelley, Mary\n'
        )
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "catalog.csv"
            path.write_text(csv_text, encoding="utf-8")
            original_cache = gs.ensure_catalog_cached
            original_db = gs.CATALOG_DB
            gs.ensure_catalog_cached = lambda: path
            gs.CATALOG_DB = Path(d) / "catalog.sqlite"
            try:
                results = gs.search_catalog_offline("austen emma")
                lookup = gs.catalog_lookup_by_id("4")
            finally:
                gs.ensure_catalog_cached = original_cache
                gs.CATALOG_DB = original_db
        titles = [r["title"] for r in results]
        self.assertEqual(titles, ["Emma"])  # AND match, audio excluded
        self.assertEqual(lookup["title"], "Frankenstein")


class MinecraftGuardrailTests(unittest.TestCase):
    def test_safe_base_name(self):
        self.assertEqual(conv.safe_base_name("a/b:c"), "a_b_c")
        self.assertEqual(conv.safe_base_name("  name.  "), "name")
        self.assertEqual(len(conv.safe_base_name("x" * 40)), conv.MAX_BASE_NAME)

    def test_page_and_part_estimates(self):
        self.assertEqual(conv.estimate_minecraft_parts(""), (0, 0))
        self.assertEqual(conv.estimate_minecraft_pages("x" * 255), 1)
        self.assertEqual(conv.estimate_minecraft_pages("x" * 256), 2)
        self.assertEqual(conv.estimate_minecraft_parts("x" * (255 * 100)), (100, 1))
        self.assertEqual(conv.estimate_minecraft_parts("x" * (255 * 101)), (101, 2))

    def test_atomic_write_keeps_lf(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "out.txt"
            conv.atomic_write_text(path, "a\nb")
            self.assertEqual(path.read_bytes(), b"a\nb")


def _pdf_writer():
    try:
        from pypdf import PdfWriter
    except ImportError:
        from PyPDF2 import PdfWriter
    return PdfWriter


class PdfRobustnessTests(unittest.TestCase):
    def test_encrypted_pdf_detected_and_opened_with_password(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "secret.pdf"
            writer = _pdf_writer()()
            writer.add_blank_page(width=72, height=72)
            writer.encrypt("hunter2")
            with path.open("wb") as f:
                writer.write(f)

            self.assertTrue(conv._is_encrypted(path))
            original = conv.PDF_PASSWORD
            conv.PDF_PASSWORD = "hunter2"
            try:
                with conv._open_pdfplumber(path) as pdf:
                    self.assertEqual(len(pdf.pages), 1)
            finally:
                conv.PDF_PASSWORD = original

    def test_ocr_skips_gracefully_when_unavailable(self):
        self.assertEqual(conv._ocr_page_from_path(Path("does-not-exist.pdf"), 0), "")

    def test_ocr_plumbing_with_mocked_engine(self):
        import pytesseract

        class FakeBitmap:
            def to_pil(self):
                return object()

            def close(self):
                pass

        class FakePage:
            def render(self, scale=2):
                return FakeBitmap()

        original_status = conv._OCR_STATUS
        original = pytesseract.image_to_string
        conv._OCR_STATUS = True  # pretend tesseract is installed
        pytesseract.image_to_string = lambda image: "OCR TEXT"
        try:
            self.assertEqual(conv._ocr_page_image(FakePage(), 1), "OCR TEXT")
        finally:
            pytesseract.image_to_string = original
            conv._OCR_STATUS = original_status

    def test_ocr_returns_empty_when_render_fails(self):
        class BrokenPage:
            def render(self, scale=2):
                raise RuntimeError("render failed")

        self.assertEqual(conv._ocr_page_image(BrokenPage(), 1), "")


    def test_gutendex_failure_backs_off_for_the_process(self):
        original_fetch = gs._get_via_curl
        original_retry = gs._GUTENDEX_RETRY_AFTER
        gs._GUTENDEX_RETRY_AFTER = 0.0
        calls = []

        def boom(url, timeout):
            calls.append(url)
            raise RuntimeError("gutendex down")

        gs._get_via_curl = boom
        try:
            with self.assertRaises(RuntimeError):
                gs.search_gutendex("x")
            with self.assertRaises(RuntimeError):
                gs.search_gutendex("x")
        finally:
            gs._get_via_curl = original_fetch
            gs._GUTENDEX_RETRY_AFTER = original_retry
        self.assertEqual(len(calls), 1)  # second call short-circuits

    def test_gutendex_invalid_json_is_a_clear_error(self):
        original_fetch = gs._get_via_curl
        original_retry = gs._GUTENDEX_RETRY_AFTER
        gs._GUTENDEX_RETRY_AFTER = 0.0
        gs._get_via_curl = lambda url, timeout: b"<html>challenge</html>"
        try:
            with self.assertRaisesRegex(RuntimeError, "invalid JSON"):
                gs.search_gutendex("x")
        finally:
            gs._get_via_curl = original_fetch
            gs._GUTENDEX_RETRY_AFTER = original_retry


if __name__ == "__main__":
    unittest.main()
