"""Tests for EPUB/Markdown import-export and notifications."""
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from booklib import formats, notify  # noqa: E402

_CONTAINER = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""

_OPF = """<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
  <manifest>
    <item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>
    <item id="ch2" href="ch2.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine><itemref idref="ch1"/><itemref idref="ch2"/></spine>
</package>"""


class FormatTests(unittest.TestCase):
    def _make_epub(self, path: Path):
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("mimetype", "application/epub+zip")
            archive.writestr("META-INF/container.xml", _CONTAINER)
            archive.writestr("OEBPS/content.opf", _OPF)
            archive.writestr("OEBPS/ch1.xhtml", "<html><head><style>x{}</style></head><body><h1>One</h1><p>Hello</p><script>bad()</script></body></html>")
            archive.writestr("OEBPS/ch2.xhtml", "<html><body><p>World</p></body></html>")

    def test_epub_spine_order_and_html_cleanup(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "book.epub"
            self._make_epub(path)
            text = formats.epub_to_text(path)
        self.assertLess(text.index("One"), text.index("Hello"))
        self.assertLess(text.index("Hello"), text.index("World"))
        self.assertNotIn("bad()", text)
        self.assertNotIn("x{}", text)

    def test_epub_missing_container_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "bad.epub"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("mimetype", "application/epub+zip")
            with self.assertRaises(ValueError):
                formats.epub_to_text(path)

    def test_markdown_to_text(self):
        markdown = "# Title\n\nSome **bold** and [a link](https://x).\n\n- one\n- two\n"
        text = formats.markdown_to_text(markdown)
        self.assertIn("Title", text)
        self.assertIn("Some bold and a link.", text)
        self.assertNotIn("**", text)
        self.assertNotIn("https://x", text)

    def test_markdown_export(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "out.md"
            formats.export_text("para one\n\npara two\n", path)
            self.assertEqual(path.read_text(), "para one\n\npara two\n")
            with self.assertRaises(ValueError):
                formats.export_text("x", Path(d) / "out.xyz")

    def test_import_text_dispatch(self):
        with tempfile.TemporaryDirectory() as d:
            txt = Path(d) / "a.txt"
            txt.write_bytes(b"hello\r\nworld")  # explicit bytes: no platform newline translation
            self.assertEqual(formats.import_text(txt), "hello\nworld\n")
            with self.assertRaises(ValueError):
                formats.import_text(Path(d) / "a.pdf")


class NotifyTests(unittest.TestCase):
    def test_candidates_are_platform_appropriate(self):
        commands = notify._candidate_commands("t", "m")
        self.assertTrue(commands)
        self.assertTrue(all(isinstance(cmd, list) and cmd for cmd in commands))

    def test_no_tool_available_returns_none(self):
        with patch.object(notify.shutil, "which", return_value=None):
            self.assertIsNone(notify.notify("t", "m", runner=lambda *a, **k: None))

    def test_uses_first_available_tool(self):
        calls = []
        with patch.object(notify.shutil, "which", return_value="/usr/bin/tool"):
            used = notify.notify("t", "m", runner=lambda cmd, **kw: calls.append(cmd))
        self.assertEqual(used, notify._candidate_commands("t", "m")[0][0])
        self.assertEqual(len(calls), 1)

    def test_runner_failure_falls_through(self):
        def runner(cmd, **kwargs):
            raise OSError("cannot run")

        with patch.object(notify.shutil, "which", return_value="/usr/bin/tool"):
            self.assertIsNone(notify.notify("t", "m", runner=runner))


if __name__ == "__main__":
    unittest.main()
