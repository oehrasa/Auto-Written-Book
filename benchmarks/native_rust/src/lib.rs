//! Experimental Rust/PyO3 kernel for booklib.validate.wrap_line (benchmarks only).
use pyo3::prelude::*;
use unicode_width::UnicodeWidthChar;

const NARROW: &str = "il.,:;'!|";

fn char_width(ch: char) -> usize {
    match ch.width() {
        Some(0) | None => 6,
        Some(w) if w >= 2 => 12,
        Some(_) => {
            if ch == ' ' {
                4
            } else if NARROW.contains(ch) {
                2
            } else {
                6
            }
        }
    }
}

fn text_width(text: &str) -> usize {
    text.chars().map(char_width).sum()
}

#[pyfunction]
fn wrap_line(line: &str, max_width: usize) -> Vec<String> {
    if line.is_empty() {
        return vec![String::new()];
    }
    let mut out: Vec<String> = Vec::new();
    let mut current: Vec<&str> = Vec::new();
    let mut current_width = 0usize;
    let mut has_content = false;

    for mut word in line.split(' ') {
        if word.is_empty() && !has_content {
            continue;
        }
        let mut word_width = text_width(word);
        let separator = if current.is_empty() { 0 } else { 4 };
        if current_width + separator + word_width <= max_width {
            current.push(word);
            current_width += separator + word_width;
            if !word.is_empty() {
                has_content = true;
            }
            continue;
        }
        if !current.is_empty() {
            out.push(current.join(" "));
            current.clear();
            current_width = 0;
            has_content = false;
        }
        while word_width > max_width {
            let mut take_width = 0usize;
            let mut end = 0usize;
            for (idx, ch) in word.char_indices() {
                let width = char_width(ch);
                if take_width + width > max_width {
                    break;
                }
                take_width += width;
                end = idx + ch.len_utf8();
            }
            if end == 0 {
                let ch = word.chars().next().unwrap();
                take_width = char_width(ch);
                end = ch.len_utf8();
            }
            out.push(word[..end].to_string());
            word = &word[end..];
            word_width -= take_width;
        }
        if !word.is_empty() {
            current = vec![word];
            current_width = word_width;
            has_content = true;
        }
    }
    if !current.is_empty() || out.is_empty() {
        out.push(current.join(" "));
    }
    out
}

#[pymodule]
fn awb_native_rust(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(wrap_line, m)?)?;
    Ok(())
}
