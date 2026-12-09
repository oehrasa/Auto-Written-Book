"""Equivalence tests: the optimized wrapping must match the old algorithm."""
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from booklib import validate  # noqa: E402


def reference_wrap_line(line: str, max_width: int) -> list[str]:
    """The pre-optimization implementation, kept as the oracle."""
    if not line:
        return [""]
    out: list[str] = []
    current = ""
    for word in line.split(" "):
        candidate = word if not current else current + " " + word
        if validate.text_width(candidate) <= max_width:
            current = candidate
            continue
        if current:
            out.append(current)
            current = ""
        while validate.text_width(word) > max_width:
            take = ""
            for ch in word:
                if validate.text_width(take + ch) > max_width:
                    break
                take += ch
            if not take:
                take = word[0]
            out.append(take)
            word = word[len(take):]
        current = word
    if current or not out:
        out.append(current)
    return out


def reference_paginate(lines, max_chars=validate.MC_PAGE_MAX_CHARS,
                       max_width=validate.MC_PAGE_MAX_WIDTH_PX,
                       max_height=validate.MC_PAGE_MAX_HEIGHT_PX) -> list[str]:
    max_lines = max(1, max_height // validate.MC_LINE_HEIGHT_PX)
    pages: list[str] = []
    current: list[str] = []
    current_chars = 0

    def flush():
        nonlocal current, current_chars
        if current:
            pages.append("\n".join(current))
            current = []
            current_chars = 0

    for line in lines:
        for visual in reference_wrap_line(line, max_width):
            added = len(visual) + 1
            if current and (current_chars + added >= max_chars or len(current) + 1 > max_lines):
                flush()
            current.append(visual)
            current_chars += added
    flush()
    return pages


class WrappingEquivalenceTests(unittest.TestCase):
    ALPHABET = "abcde fghij ABC 0123.,!?-   _"

    def _random_lines(self, rng, count):
        return [
            "".join(rng.choice(self.ALPHABET) for _ in range(rng.randint(0, 150)))
            for _ in range(count)
        ]

    def test_random_lines_match_reference(self):
        rng = random.Random(2026)
        for _ in range(300):
            line = "".join(rng.choice(self.ALPHABET) for _ in range(rng.randint(0, 200)))
            for width in (10, 30, 57, 114):
                with self.subTest(line=line[:30], width=width):
                    self.assertEqual(validate.wrap_line(line, width), reference_wrap_line(line, width))

    def test_pathological_words(self):
        for line in ("x" * 300, "short " + "y" * 200 + " tail", "     ", "a  b   c", "W" * 50 + " i"):
            for width in (5, 19, 33, 114):
                self.assertEqual(validate.wrap_line(line, width), reference_wrap_line(line, width))

    def test_paginate_matches_reference(self):
        rng = random.Random(99)
        for _ in range(60):
            lines = self._random_lines(rng, rng.randint(0, 40))
            self.assertEqual(validate.paginate(lines), reference_paginate(lines))


if __name__ == "__main__":
    unittest.main()
