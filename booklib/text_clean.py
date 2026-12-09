"""Pure text cleaning, repair and grouping helpers (no I/O, no settings)."""
import re


def decode_with_shift(text, shift):
    """Decode with a specific Caesar cipher shift"""
    result = []
    for char in text:
        if 'a' <= char <= 'z':
            new_shift = shift % 26
            result.append(chr((ord(char) - ord('a') + new_shift) % 26 + ord('a')))
        elif 'A' <= char <= 'Z':
            new_shift = shift % 26
            result.append(chr((ord(char) - ord('A') + new_shift) % 26 + ord('A')))
        else:
            result.append(char)
    return ''.join(result)

def auto_detect_shift(text, sample_size=200):
    """Auto-detect the cipher shift by trying all possibilities"""
    if not text or len(text) < 50:
        return 0
    
    sample = text[:sample_size].lower()
    common_words = ['the', 'and', 'for', 'you', 'are', 'this', 'that', 'have', 'chapter', 'table', 'contents']
    
    best_shift = 0
    best_score = 0
    
    for shift in range(26):
        for direction in [1, -1]:
            test_shift = shift * direction
            decoded_sample = decode_with_shift(sample, test_shift)
            score = sum(1 for word in common_words if word in decoded_sample)
            if score > best_score:
                best_score = score
                best_shift = test_shift
    
    return best_shift

def is_text_broken(text):
    """Check if extracted text has spacing issues.

    Deliberately only looks at the space-to-word ratio. An earlier
    camelCase heuristic ([a-z][A-Z][a-z]) flagged perfectly normal text
    containing names like iPhone, eBay or McDonald's, which then sent
    every such page through the slower word-reconstruction path.
    """
    if not text or len(text) < 100:
        return False

    sample = text[:500]  # check first 500 chars

    # Normal prose has a space roughly every 5-6 characters. If almost
    # none appear, words were glued together regardless of how many
    # 3+ letter tokens we can find.
    if len(sample) >= 100 and sample.count(' ') < len(sample) * 0.05:
        return True

    words = re.findall(r'\b[a-zA-Z]{3,}\b', sample)
    if len(words) < 5:
        return False

    space_count = sample.count(' ')
    word_count = len(words)

    # If there are many words but few spaces, text is likely broken
    # (words glued together by the PDF extractor).
    return space_count < word_count * 0.4

def reconstruct_from_words(words):
    """Rebuild text from word list with proper spacing."""
    if not words:
        return ""
    
    # Sort by vertical then horizontal position
    words.sort(key=lambda w: (round(w['top'], 1), w['x0']))
    
    lines = []
    current_line_words = []
    current_y = None
    
    for word in words:
        word_text = word['text'].strip()
        if not word_text:
            continue
        
        word_top = word['top']
        
        # New line if vertical difference > 5 pixels
        if current_y is None or abs(word_top - current_y) > 5:
            if current_line_words:
                line_text = ' '.join([w['text'] for w in current_line_words])
                lines.append(line_text)
                current_line_words = []
            current_y = word_top
        
        current_line_words.append(word)
    
    # Add the last line
    if current_line_words:
        line_text = ' '.join([w['text'] for w in current_line_words])
        lines.append(line_text)
    
    return '\n'.join(lines)

def fix_glued_words(text):
    """Intelligently fix words that are glued together."""
    if not text:
        return ""
    
    # Function to fix individual glued words
    def fix_single_word(match):
        word = match.group(0)
        
        # Don't fix: short words, proper nouns, acronyms
        if len(word) < 6 or word.isupper() or word.istitle():
            return word
        
        # Don't fix this
        common_compounds = {
            'something', 'anything', 'everything', 'nothing',
            'someone', 'anyone', 'everyone', 'somebody',
            'anybody', 'everybody', 'nobody', 'somewhere',
            'anywhere', 'everywhere', 'nowhere', 'whenever',
            'wherever', 'whatever', 'whichever', 'whoever',
            'whomever', 'however', 'meanwhile', 'otherwise',
            'somewhat', 'anyhow', 'anyway', 'forever'
        }
        
        if word.lower() in common_compounds:
            return word

        # A lowercase-to-uppercase transition is only a likely glue point
        # when the trailing chunk isn't one of these common suffixes
        # ("somethingElse" is one word, "helloWorld" is two).
        common_suffixes = {
            'else', 'thing', 'one', 'body', 'where', 'ever', 'how',
            'self', 'time', 'day', 'night', 'side', 'way', 'wise',
            'less', 'ness', 'man', 'men', 'woman', 'women',
        }

        # Find lowercase to uppercase transitions
        for i in range(1, len(word) - 2):
            if word[i-1].islower() and word[i].isupper():
                first_part = word[:i]
                second_part = word[i:]
                # Single-letter prefixes ("iPhone", "eBay") are not glue.
                if len(first_part) < 2:
                    continue
                if second_part.lower() in common_suffixes:
                    continue
                # Check if second part looks like a word
                if len(second_part) >= 3 and re.search(r'[aeiouyAEIOUY]', second_part):
                    # Check if this might be intentional
                    if second_part[0].isupper() and second_part[1:].islower():
                        return word[:i] + ' ' + word[i:]

        return word

    # Apply to potential glued words
    text = re.sub(r'\b[a-z]+[A-Z][a-zA-Z]{2,}\b', fix_single_word, text)

    # Fix punctuation spacing without touching decimals ("3.14"),
    # thousands separators ("1,000") or single-letter abbreviations
    # ("e.g.", "U.S.A.").
    text = re.sub(r'\s+([,;:!?])', r'\1', text)
    text = re.sub(r'\s+\.(?=\s|$)', '.', text)
    text = re.sub(r'(?<!\d)([,;:!?])(?=[A-Za-z])', r'\1 ', text)
    text = re.sub(r'(?<=[A-Za-z]{2})\.(?=[A-Za-z])', '. ', text)

    return text

def remove_gutenberg_boilerplate(text):
    """
    Strip Project Gutenberg's injected header/footer boilerplate.

    Cuts everything up through the "*** START OF THE PROJECT
    GUTENBERG EBOOK ... ***" banner (including a Transcriber's Note
    block immediately after it, if present), and everything from the
    "*** END OF THE PROJECT GUTENBERG EBOOK ... ***" banner onward
    (the license text at the end of every Gutenberg file).

    Different Gutenberg files wrap this banner differently ("* * *"
    vs "***", spread across 1-3 lines), so this matches on the
    "start/end of ... project gutenberg" phrase rather than exact
    punctuation. Safe to call on non-Gutenberg text -- if no banner
    is found, the text is returned unchanged.
    """
    if not text:
        return text

    normalized = text.replace('\r\n', '\n').replace('\r', '\n')
    lines = normalized.split('\n')

    start_pattern = re.compile(r"start of th(?:e|is) project gutenberg", re.IGNORECASE)
    end_pattern = re.compile(r"end of th(?:e|is) project gutenberg", re.IGNORECASE)
    closing_asterisks = re.compile(r"(\*\s*){3,}$")

    start_index = next((i for i, line in enumerate(lines) if start_pattern.search(line)), None)

    if start_index is not None:
        # The banner text itself can spill onto the next couple of
        # lines before its closing "* * *" / "***" -- walk forward
        # to find where it actually ends.
        banner_end = start_index
        for j in range(start_index, min(start_index + 6, len(lines))):
            banner_end = j
            stripped = lines[j].strip()
            if closing_asterisks.search(stripped) or not stripped:
                break

        lines = lines[banner_end + 1:]

        # Drop a leading "Transcriber's Note" block, if present.
        # It runs until the next blank line.
        for k, line in enumerate(lines[:5]):
            if re.match(r"transcriber\W?s note", line.strip(), re.IGNORECASE):
                note_end = k
                for m in range(k, len(lines)):
                    note_end = m
                    if not lines[m].strip():
                        break
                lines = lines[note_end + 1:]
                break

    end_index = next((i for i, line in enumerate(lines) if end_pattern.search(line)), None)
    if end_index is not None:
        lines = lines[:end_index]

    return '\n'.join(lines).strip()

def find_leftover_gutenberg_mentions(text):
    """
    Safety net for the boilerplate strip above. Gutenberg's license only
    requires the header/footer AND every reference to the "Project
    Gutenberg" name be removed before the text is unrestricted, this
    catches anything remove_gutenberg_boilerplate() missed (nonstandard
    footer formats, a stray "Produced by ... for Project Gutenberg" credit
    line, etc.) so it can be reviewed before publishing instead of assumed.
    Returns matching lines (empty list = clean).
    """
    if not text:
        return []
    return [line.strip() for line in text.splitlines() if "gutenberg" in line.lower()]

def clean_text(text):
    """Clean and normalize extracted text."""
    if not text:
        return ""
    
    # remove unwanted characters
    unwanted_chars = [
        "\x00", "\x0c", "\ufeff", "\u200b", "\u200e", "\u200f",
        "�", "﻿", "￼", "\u2028", "\u2029", "\uFEFF"
    ]
    
    for char in unwanted_chars:
        text = text.replace(char, "")
    
    symbols = ["●", "■", "•", "◦", "○", "□", "▪", "▫"]
    for symbol in symbols:
        text = text.replace(symbol, "")

    text = text.replace('\r\n', '\n').replace('\r', '\n')

    # Cut Project Gutenberg's injected header/footer boilerplate,
    # if this text came from a Gutenberg-sourced book.
    text = remove_gutenberg_boilerplate(text)

    # Fix multiple spaces (but let intentional indent)
    lines = text.splitlines()
    cleaned_lines = []
    
    for line in lines:
        line = line.rstrip()
        # Collapse multiple spaces into single space
        line = re.sub(r'[ \t]+', ' ', line)
        
        # Fix common PDF artifacts
        line = re.sub(r'\s+-\s+', '-', line)  # Hyphens
        line = re.sub(r'\s+/\s+', '/', line)  # Slashes
        line = re.sub(r'\s+&\s+', '&', line)  # Ampersands 
        cleaned_lines.append(line)

    result_lines = []
    blank_count = 0
    
    for line in cleaned_lines:
        if not line.strip():  #blank line
            blank_count += 1
            if blank_count <= 1:
                result_lines.append("")
        else:
            blank_count = 0
            result_lines.append(line)
    
    return '\n'.join(result_lines)

def limit_blank_lines(text, max_blank=1):
    lines = text.splitlines()
    result_lines = []
    blank_count = 0
    
    for line in lines:
        if line.strip() == "":
            blank_count += 1
            if blank_count <= max_blank:
                result_lines.append("")
        else:
            blank_count = 0
            result_lines.append(line)
    
    return "\n".join(result_lines)

def derive_group_name(name: str, max_len: int | None = None) -> str:
    normalized = re.sub(r"[-_]+", " ", name).strip()
    normalized = re.sub(r"\s+", " ", normalized)

    # normalize fused forms like '1prologue' etc.
    normalized = re.sub(r"(?i)(\d)(?=(?:prologue|epilogue)\b)", r"\1 ", normalized)

    # remove trailing bracketed metadata
    normalized = re.sub(r"\s*\([^)]*\)\s*$", "", normalized).strip()

    # keep a marker for prologue/epilogue so we can keep it in group name if present
    suffix_marker = ""
    marker_match = re.search(r"\b(prologue|epilogue)\b", normalized, flags=re.IGNORECASE)
    if marker_match:
        suffix_marker = marker_match.group(1).capitalize()

    # drop volume/chapter/part labels and numeric tokens
    normalized = re.sub(r"\b(?:volume|vol(?:ume)?|v|chapter|ch|part|episode|ep)\b\.?", "", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"\b\d+\b", "", normalized)
    normalized = re.sub(r"\b(?:prologue|epilogue)\b", "", normalized, flags=re.IGNORECASE)

    normalized = re.sub(r"\s+", " ", normalized).strip()
    if suffix_marker:
        normalized = f"{normalized} {suffix_marker}".strip()

    result = normalized or name
    if max_len is not None and len(result) > max_len:
        # Cap on a word boundary; only hard-cut a single over-long word.
        words = []
        for word in result.split():
            candidate = " ".join(words + [word])
            if len(candidate) <= max_len:
                words.append(word)
        result = " ".join(words) or result[:max_len].rstrip()
    return result

def get_pdf_group_name(pdf_name):
    """Group PDFs by series name while avoiding per-volume numeric subfolders."""
    return derive_group_name(pdf_name.stem)
