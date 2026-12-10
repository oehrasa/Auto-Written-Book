# cython: language_level=3, boundscheck=False, wraparound=False, cdivision=True
"""Experimental Cython kernel for booklib.validate.wrap_line (benchmarks only)."""
import unicodedata

from cpython.unicode cimport PyUnicode_READ_CHAR

cdef int _ASCII[128]
cdef dict _UNICODE_CACHE = {}
cdef str _NARROW = "il.,:;'!|"


cdef inline int _ascii_width(int code):
    cdef str ch = chr(code)
    if code == 32:
        return 4
    if ch in _NARROW:
        return 2
    return 6


for _i in range(128):
    _ASCII[_i] = _ascii_width(_i)


cdef inline int _char_width(Py_UCS4 code):
    cdef str ch
    cdef object cached
    cdef int width
    if code < 128:
        return _ASCII[code]
    ch = chr(code)
    cached = _UNICODE_CACHE.get(ch)
    if cached is None:
        width = 12 if unicodedata.east_asian_width(ch) in ("W", "F") else 6
        _UNICODE_CACHE[ch] = width
        return width
    return cached


cdef long _text_width(str text):
    cdef Py_ssize_t i, n = len(text)
    cdef long total = 0
    for i in range(n):
        total += _char_width(PyUnicode_READ_CHAR(text, i))
    return total


def wrap_line(str line, int max_width=114):
    if not line:
        return [""]
    cdef list out = []
    cdef list current = []
    cdef long current_width = 0
    cdef list words = line.split(" ")
    cdef str word
    cdef long word_width
    cdef int separator
    cdef bint has_content = False
    cdef Py_ssize_t end, n
    cdef long take_width
    cdef int width

    for word in words:
        if not word and not has_content:
            continue
        word_width = _text_width(word)
        separator = _ASCII[32] if current else 0
        if current_width + separator + word_width <= max_width:
            current.append(word)
            current_width += separator + word_width
            if word:
                has_content = True
            continue
        if current:
            out.append(" ".join(current))
            current = []
            current_width = 0
            has_content = False
        while word_width > max_width:
            n = len(word)
            take_width = 0
            end = 0
            while end < n:
                width = _char_width(PyUnicode_READ_CHAR(word, end))
                if take_width + width > max_width:
                    break
                take_width += width
                end += 1
            if end == 0:
                take_width = _char_width(PyUnicode_READ_CHAR(word, 0))
                end = 1
            out.append(word[:end])
            word = word[end:]
            word_width -= take_width
        if word:
            current = [word]
            current_width = word_width
            has_content = True
    if current or not out:
        out.append(" ".join(current))
    return out
