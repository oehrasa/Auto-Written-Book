"""Tests for naming suggestions, Minecraft validation and PDF metadata."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from booklib import config, naming, pdfmeta, validate  # noqa: E402


class NamingTests(unittest.TestCase):
    def test_full_title_packed_on_word_boundary(self):
        self.assertEqual(naming.suggest_base_name("Overlord Volume 04 - The Lizardman Heroes"), "Overlord Lizardman")

    def test_stop_words_dropped_before_content(self):
        self.assertEqual(naming.suggest_base_name("Secrets of the Silent Witch vol 1"), "Secrets Silent Witch")

    def test_short_title_kept_whole(self):
        self.assertEqual(naming.suggest_base_name("The King in Yellow"), "The King in Yellow")

    def test_volume_markers_removed(self):
        self.assertEqual(naming.suggest_base_name("DanMachi - Volume 01"), "DanMachi")

    def test_leading_number_removed(self):
        self.assertEqual(naming.suggest_base_name("01 - Prologue"), "Prologue")

    def test_author_then_group_fallback(self):
        self.assertEqual(naming.suggest_base_name("01", "Austen, Jane"), "Austen")
        self.assertEqual(naming.suggest_base_name("", "", "Overlord"), "Overlord")

    def test_never_cuts_a_word(self):
        long_word = "Supercalifragilisticexpialidocious"
        result = naming.suggest_base_name(long_word)
        self.assertNotIn(result, long_word[: len(result)])  # not a prefix of the word
        self.assertLessEqual(len(result), config.MAX_BASE_NAME)

    def test_always_within_budget(self):
        for title in ["A " * 50, "Battleships of the Bismarck class", "x" * 200]:
            self.assertLessEqual(len(naming.suggest_base_name(title)), config.MAX_BASE_NAME)


class ValidateTests(unittest.TestCase):
    def test_paginate_respects_line_count(self):
        pages = validate.paginate([f"line {i}" for i in range(100)])
        max_lines = config.MC_PAGE_MAX_HEIGHT_PX // config.MC_LINE_HEIGHT_PX
        for page in pages:
            self.assertLessEqual(len(page.split("\n")), max_lines)
            self.assertLess(len(page), config.MC_PAGE_MAX_CHARS)

    def test_long_line_is_wrapped(self):
        pages = validate.paginate(["word " * 200])
        self.assertGreater(len(pages), 1)

    def test_control_and_bidi_chars_flagged(self):
        report = validate.validate_text("hello\x00world\n\u202e evil")
        codes = {issue.code for issue in report.issues}
        self.assertIn("control-chars", codes)
        self.assertIn("bidi-chars", codes)

    def test_empty_text_is_error(self):
        report = validate.validate_text("   \n")
        self.assertIn("empty", {i.code for i in report.errors})

    def test_wide_line_warns(self):
        report = validate.validate_text("W" * 300)
        self.assertIn("line-too-wide", {i.code for i in report.warnings})

    def test_chapter_detection(self):
        chapters = validate.find_chapters(["CHAPTER I", "text", "  Chapter II: Return ", "more"])
        self.assertEqual([c.title for c in chapters], ["CHAPTER I", "Chapter II: Return"])

    def test_split_plan_cuts_before_chapter(self):
        pages = [f"page {i}" for i in range(250)]
        pages[89] = "CHAPTER TWO\npage 90"
        pages[179] = "CHAPTER THREE\npage 180"
        plan = validate.build_split_plan(pages, pages_per_book=100)
        self.assertEqual(plan[0].end_page, 89)
        self.assertTrue(plan[0].cut_at_chapter)
        self.assertEqual(plan[1].start_page, 90)

    def test_split_plan_ignores_early_chapter(self):
        pages = [f"page {i}" for i in range(150)]
        pages[9] = "CHAPTER TWO\npage 10"
        plan = validate.build_split_plan(pages, pages_per_book=100)
        self.assertEqual(plan[0].end_page, 100)
        self.assertFalse(plan[0].cut_at_chapter)

    def test_path_component_windows_rules(self):
        self.assertTrue(validate.validate_path_component("CON"))
        self.assertTrue(validate.validate_path_component("a:b"))
        self.assertTrue(validate.validate_path_component("name."))
        self.assertEqual(validate.validate_path_component("Overlord V1P"), [])

    def test_format_report_mentions_parts(self):
        pages = [f"page {i}" for i in range(150)]
        report = validate.Report([], len(pages), 2, [], validate.build_split_plan(pages, 100))
        lines = validate.format_report(report)
        self.assertTrue(any("part 1" in line for line in lines))

    def test_group_name_sign_capacity(self):
        self.assertEqual(validate.validate_group_name("Overlord"), [])
        self.assertTrue(validate.validate_group_name("Supercalifragilistic " * 10))


class PdfMetadataTests(unittest.TestCase):
    def _write_pdf(self, path, metadata):
        try:
            from pypdf import PdfWriter
        except ImportError:
            from PyPDF2 import PdfWriter
        writer = PdfWriter()
        writer.add_blank_page(width=72, height=72)
        writer.add_metadata(metadata)
        with path.open("wb") as f:
            writer.write(f)

    def test_reads_title_and_author(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "book.pdf"
            self._write_pdf(path, {"/Title": "A Real Title", "/Author": "Jane Austen"})
            self.assertEqual(pdfmeta.read_pdf_metadata(path), {"title": "A Real Title", "author": "Jane Austen"})

    def test_filters_junk_metadata(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "book.pdf"
            self._write_pdf(path, {"/Title": "Microsoft Word - draft.doc", "/Author": "Administrator"})
            self.assertEqual(pdfmeta.read_pdf_metadata(path), {})

    def test_missing_file_is_safe(self):
        self.assertEqual(pdfmeta.read_pdf_metadata(Path("does-not-exist.pdf")), {})


if __name__ == "__main__":
    unittest.main()
