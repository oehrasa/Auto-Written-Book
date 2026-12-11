#!/usr/bin/env python3
"""
such silly program to convert .pdf literature into .txt format which then can be used for BookImporter module inside AutoBookshelf addon,
why pdf you might ask? well this project is originally made for overlord lightnovel that i got from some random drive sharing.
also thanks to A-kun for recomending rich library to me, so sorry if the code a bit too much, its badly maintained.

now also builds/publishes index.json so the BookImporter module can fetch the
library remotely over GitHub Pages instead of needing the .txt files locally.
"""
import os
import shutil

from rich import print
from rich.panel import Panel
from rich.traceback import install
install()
from rich.progress import Progress
import pdfplumber

from booklib.config import (
    SCRIPT_DIR, input_folder, MAX_BASE_NAME, MAX_GROUP_NAME, SAVED_LIST_PATH,
    MC_PAGES_PER_BOOK, MC_CHARS_PER_PAGE,
    GITHUB_USER, GITHUB_REPO, GITHUB_BRANCH, GITHUB_PAGES_BASE,
    DATA_REPO_DIR, MANIFEST_PATH,
    STATE_DIR, MINECRAFT_BOOKS, CATALOG_CACHE_PATH, CATALOG_DB_PATH, MIRROR_HOST,
    SUBMISSION_REPO, SUBMISSION_BASE_BRANCH,
)
from booklib.ui import console, rainbow, ensure_data_repo_exists
from booklib.text_clean import (
    decode_with_shift, auto_detect_shift, is_text_broken, reconstruct_from_words,
    fix_glued_words, remove_gutenberg_boilerplate, find_leftover_gutenberg_mentions,
    clean_text, limit_blank_lines, derive_group_name, get_pdf_group_name,
)
from booklib.mcformat import safe_base_name, estimate_minecraft_pages, estimate_minecraft_parts
from booklib.naming import suggest_base_name
from booklib.pdfmeta import read_pdf_metadata
from booklib.validate import validate_text, format_report, validate_group_name
from booklib.manifest import (
    atomic_write_text, next_volume_number, metadata_path_for, write_book_metadata,
    read_book_metadata, build_manifest, write_manifest,
)
from booklib.gitpub import git_publish, publish_to_github
from booklib.parallel import extract_many

list_of_item = []
ENABLE_DECODING = False  # set True to enable auto-decoding or False & will skips decoding

# Extraction backend: "plumber" (default, layout-aware) or "pdfium"
# (much faster, fewer layout heuristics). Override with:
#   PDFCON_EXTRACTOR=pdfium python pdfcon.py
EXTRACTOR = os.environ.get("PDFCON_EXTRACTOR", "plumber").strip().lower()
PDF_PASSWORD = os.environ.get("PDFCON_PDF_PASSWORD")
OCR_ENABLED = os.environ.get("PDFCON_OCR", "1").strip().lower() not in ("0", "false", "no")
QUIET = False  # suppress per-page output (set by parallel workers)
_OCR_STATUS = None  # None = unchecked, True/False = tesseract available?
_OCR_WARNED = False

# pdfcon doubles as the compatibility facade for the booklib package --
# gutenberg_scraper.py and Backfill_gutenberg_metadata.py import these
# names from here (`import pdfcon as conv`). Keep them re-exported.
__all__ = [
    "SCRIPT_DIR", "input_folder", "MAX_BASE_NAME", "SAVED_LIST_PATH",
    "MC_PAGES_PER_BOOK", "MC_CHARS_PER_PAGE",
    "GITHUB_USER", "GITHUB_REPO", "GITHUB_BRANCH", "GITHUB_PAGES_BASE",
    "DATA_REPO_DIR", "MANIFEST_PATH",
    "MAX_GROUP_NAME", "STATE_DIR", "MINECRAFT_BOOKS", "CATALOG_CACHE_PATH",
    "CATALOG_DB_PATH", "MIRROR_HOST", "SUBMISSION_REPO", "SUBMISSION_BASE_BRANCH",
    "console", "rainbow", "ensure_data_repo_exists",
    "decode_with_shift", "auto_detect_shift", "is_text_broken", "reconstruct_from_words",
    "fix_glued_words", "remove_gutenberg_boilerplate", "find_leftover_gutenberg_mentions",
    "clean_text", "limit_blank_lines", "derive_group_name", "get_pdf_group_name",
    "safe_base_name", "estimate_minecraft_pages", "estimate_minecraft_parts",
    "atomic_write_text", "next_volume_number", "metadata_path_for", "write_book_metadata",
    "read_book_metadata", "build_manifest", "write_manifest",
    "git_publish", "publish_to_github",
    "list_of_item", "ENABLE_DECODING", "EXTRACTOR", "PDF_PASSWORD", "OCR_ENABLED",
]

def read_to_file():
    saved_list = SAVED_LIST_PATH
    try:
        with saved_list.open("r", encoding="utf-8") as file:
            console.log("[#f7f5ba]List is successfully loaded from[/#f7f5ba] [underline #524997]Saved_list[/underline #524997].[#f5e0dc]txt[/#f5e0dc]")
            for x in file:
                name = x.strip()
                if name and name not in list_of_item:
                    list_of_item.append(name)

        if not list_of_item:
            console.log("[dim bright_black]Saved_list.txt is empty, starting with an empty list[/dim bright_black]")
        

    except FileNotFoundError:
        console.log("[dim grey]Saved_list.txt not found, starting with an empty list[/dim grey]")
    except Exception as e:
       console.log(f"[dim dark_red]An error occurred while loading the file: [italic]{e}[/italic][/dim dark_red]")

def get_base_name(pdf_files=None):
    if pdf_files:
        print("\n[bold #74c7ec]This base name will be used for ALL of the following PDFs[/bold #74c7ec] [dim](one base name, auto-numbered per group)[/dim]:")
        for pdf in pdf_files:
            print(f"  [#FF8C42]-{pdf.name}[/#FF8C42]")
        print()

    suggestion = ""
    if pdf_files:
        metadata = read_pdf_metadata(pdf_files[0])
        suggestion = suggest_base_name(
            metadata.get("title") or pdf_files[0].stem,
            metadata.get("author", ""),
        )
    hint = f"[bright_yellow]Enter = '{suggestion}'[/bright_yellow]" if suggestion else ""

    while True:
        base_name = console.input(f"[bold][#C0392B]En[/#C0392B][#b87c5a]ter[/#b87c5a] [bright_black]the[/bright_black] [#a5479b]book[/#a5479b] [#d6d6d6]title for the PDFs listed above[/#d6d6d6][/bold] ([#74c7ecD]{MAX_BASE_NAME}[/#74c7ecD] [italic][#FF006E]characters[/#FF006E][/italic] [bold][#f38ba8]max[/#f38ba8][/bold]{', ' + hint if hint else ''}): ").strip()
        if not base_name:
            if suggestion:
                base_name = suggestion
            else:
                console.log("[italic red]Error: name cannot be[/italic red] [dim bright_black]empty[/dim bright_black]")
                continue
        if len(base_name) > MAX_BASE_NAME:
            console.log(f"[bold bright_red]Error: name should not be more than[/bold bright_red] [#74c7ecD]{MAX_BASE_NAME}[/#74c7ecD] [underline #eba0ac]characters[/underline #eba0ac]")
            continue
        safe = safe_base_name(base_name)
        if safe != base_name:
            console.log(f"[dim yellow]Using '{safe}' (removed characters unsafe in file names).[/dim yellow]")
        return safe

def preview_structure(groups, base_names):
    print("\n[#fbf2c2]========== PREVIEW ==========[/#fbf2c2]\n")
    for group_name, pdfs in groups.items():
        group_base = base_names[group_name]
        print(f"[bold #eda90c]{group_name}/[/bold #eda90c] [dim](base: {group_base})[/dim]")
        for i, pdf in enumerate(pdfs, start=1):
            txt_name = f"[#aae965]{group_base} V{i}P.txt[/#aae965]"
            print(f" L [#5da817]{txt_name}[/#5da817] [#e0160c]is from[/#e0160c] [#FF8C42]{pdf.name}[/#FF8C42]")
        print()
    print("[#ffec9d]======= BOTTOM PREVIEW ======[/#ffec9d]\n")

def _is_encrypted(pdf_path) -> bool:
    try:
        try:
            from pypdf import PdfReader
        except ImportError:
            from PyPDF2 import PdfReader
        with pdf_path.open("rb") as f:
            return bool(PdfReader(f).is_encrypted)
    except Exception:
        return False

def _prompt_password(pdf_path):
    """PDF_PASSWORD if set, else asks once. Returns None when the user gives up."""
    if PDF_PASSWORD:
        return PDF_PASSWORD
    if QUIET:
        raise RuntimeError(f"{pdf_path.name} is password-protected and no password was configured")
    password = console.input(
        f"[#fee048]{pdf_path.name}[/#fee048] is password-protected. "
        "Password ([bright_yellow]blank = skip[/bright_yellow]): "
    ).strip()
    return password or None

def _open_pdfplumber(pdf_path):
    try:
        return pdfplumber.open(pdf_path, password=PDF_PASSWORD)
    except Exception:
        if not _is_encrypted(pdf_path):
            raise
        password = _prompt_password(pdf_path)
        if password is None:
            raise
        return pdfplumber.open(pdf_path, password=password)

def _finalize_page_text(page_text):
    """Shared per-page post-processing (glue repair + optional cipher decode)."""
    if not page_text:
        return ""
    page_text = fix_glued_words(page_text)
    if ENABLE_DECODING:
        shift = auto_detect_shift(page_text)
        if shift != 0:
            page_text = decode_with_shift(page_text, shift)
    return page_text

def _ocr_page_image(page, page_num):
    """OCR a rendered pypdfium2 page, if pytesseract + tesseract are installed."""
    global _OCR_STATUS, _OCR_WARNED
    if _OCR_STATUS is None:
        try:
            import pytesseract  # noqa: F401
            _OCR_STATUS = shutil.which("tesseract") is not None
        except ImportError:
            _OCR_STATUS = False
    if not _OCR_STATUS:
        if not _OCR_WARNED and OCR_ENABLED and not QUIET:
            console.log("[dim yellow]OCR skipped: tesseract is not installed.[/dim yellow]")
            _OCR_WARNED = True
        return ""
    try:
        import pytesseract
        bitmap = page.render(scale=2)
        try:
            image = bitmap.to_pil()
        finally:
            bitmap.close()
        return pytesseract.image_to_string(image)
    except Exception as e:
        if not QUIET:
            console.log(f"[dim yellow]OCR failed on page {page_num}: {e}[/dim yellow]")
        return ""

def _ocr_page_from_path(pdf_path, page_index):
    """OCR one page through a short-lived pdfium handle (plumber path helper)."""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return ""
    try:
        doc = pdfium.PdfDocument(str(pdf_path), password=PDF_PASSWORD)
    except Exception:
        return ""
    try:
        page = doc[page_index]
        try:
            return _ocr_page_image(page, page_index + 1)
        finally:
            page.close()
    finally:
        doc.close()

def _pdf_to_text_plumber(pdf_path, progress_callback=None):
    """PDF extraction using pdfplumber (layout-aware, slower)."""
    text = ""

    try:
        with _open_pdfplumber(pdf_path) as pdf:
            pdf_name = pdf_path.name
            if not QUIET:
                print(f"[#fee048]Extracting[/#fee048]: [#FF8C42]{pdf_name}[/#FF8C42]")

            total_pages = len(pdf.pages)
            with Progress(disable=QUIET) as progress:
                task = progress.add_task(f"[#9B59B6]Pages[/#9B59B6] [#e0160c]From[/#e0160c] [#39FF14]{pdf_name}[/#39FF14]", total=total_pages)

                for page_num in range(1, total_pages + 1):
                    page = pdf.pages[page_num - 1]
                    # Try standard extraction first
                    page_text = page.extract_text(layout=False)

                    # Check if text is broken
                    if is_text_broken(page_text):
                        # Extract words and reconstruct
                        words = page.extract_words(
                            x_tolerance=2,
                            y_tolerance=3,
                            keep_blank_chars=False,
                            use_text_flow=True,
                            split_at_punctuation=True
                        )

                        if words:
                            page_text = reconstruct_from_words(words)
                        else:
                            # Fallback: try with layout
                            page_text = page.extract_text(layout=True)

                    # If there is still no text, try different parameters
                    if not page_text or len(page_text.strip()) < 20:
                        page_text = page.extract_text(
                            x_tolerance=1,
                            y_tolerance=2,
                            layout=False,
                            use_text_flow=False
                        )

                    page_text = _finalize_page_text(page_text)

                    # Image-only page: try OCR if the tooling is available.
                    if not page_text.strip() and OCR_ENABLED:
                        page_text = _ocr_page_from_path(pdf_path, page_num - 1)

                    if page_text:
                        text += page_text + "\n\n"
                    else:
                        if not QUIET:
                            print(f"  [dim dark_magenta]Page[/dim dark_magenta] [underline #d5679d]{page_num}[/underline #d5679d]: [yellow]No text extracted[/yellow]")

                    progress.update(task, advance=1)
                    if progress_callback:
                        progress_callback(page_num, total_pages)

    except Exception as e:
        console.log(f"[dim yellow]Error extracting[/dim yellow] {pdf_path}: {e}")

        # Discard whatever partial text pdfplumber managed to extract --
        # otherwise the fallback below appends the whole document again
        # and the output ends up duplicated.
        text = ""

        # last resort, try pypdf (PyPDF2 is its deprecated predecessor)
        try:
            try:
                from pypdf import PdfReader
            except ImportError:
                from PyPDF2 import PdfReader
            with pdf_path.open('rb') as f:
                reader = PdfReader(f)
                if reader.is_encrypted and not PDF_PASSWORD:
                    reader.decrypt("")
                if progress_callback:
                    progress_callback(0, len(reader.pages))
                for page_number, page in enumerate(reader.pages, start=1):
                    page_text = _finalize_page_text(page.extract_text())
                    if progress_callback:
                        progress_callback(page_number, len(reader.pages))
                    if page_text:
                        text += page_text + "\n\n"
            console.log(f"[#FFD93D]Used pypdf fallback for[/#FFD93D] [olive]{pdf_path.name}[/olive]")
        except Exception as e2:
            console.log(f"[bold dark_red]All extraction methods failed:[/bold dark_red] {e2}")
            console.print_exception()

    return text

def pdf_to_text_pdfium(pdf_path, progress_callback=None):
    """Fast extraction via pypdfium2 (PDFCON_EXTRACTOR=pdfium).

    Noticeably quicker on large books, but does less layout repair than the
    pdfplumber path -- good default for already-text-clean PDFs.
    """
    import pypdfium2 as pdfium

    text = ""
    password = PDF_PASSWORD
    try:
        doc = pdfium.PdfDocument(str(pdf_path), password=password)
    except Exception:
        if not _is_encrypted(pdf_path):
            raise
        password = _prompt_password(pdf_path)
        if password is None:
            return ""
        doc = pdfium.PdfDocument(str(pdf_path), password=password)

    try:
        total_pages = len(doc)
        pdf_name = pdf_path.name
        if not QUIET:
            print(f"[#fee048]Extracting[/#fee048]: [#FF8C42]{pdf_name}[/#FF8C42] [dim](pdfium)[/dim]")
        with Progress(disable=QUIET) as progress:
            task = progress.add_task(f"[#9B59B6]Pages[/#9B59B6] [#e0160c]From[/#e0160c] [#39FF14]{pdf_name}[/#39FF14]", total=total_pages)
            for page_num in range(total_pages):
                page = doc[page_num]
                try:
                    textpage = page.get_textpage()
                    try:
                        page_text = textpage.get_text_range()
                    finally:
                        textpage.close()

                    page_text = _finalize_page_text(page_text)
                    if not page_text.strip() and OCR_ENABLED:
                        page_text = _ocr_page_image(page, page_num + 1)

                    if page_text:
                        text += page_text + "\n\n"
                    else:
                        if not QUIET:
                            print(f"  [dim dark_magenta]Page[/dim dark_magenta] [underline #d5679d]{page_num + 1}[/underline #d5679d]: [yellow]No text extracted[/yellow]")
                finally:
                    page.close()
                progress.update(task, advance=1)
                if progress_callback:
                    progress_callback(page_num + 1, total_pages)
    finally:
        doc.close()

    return text

def pdf_to_text(pdf_path, progress_callback=None):
    """Universal PDF text extraction that works with all formats.

    ``progress_callback(current_page, total_pages)`` is optional and is used
    by the TUI/queue to show real progress instead of a Rich bar.
    """
    if EXTRACTOR == "pdfium":
        return pdf_to_text_pdfium(pdf_path, progress_callback=progress_callback)
    return _pdf_to_text_plumber(pdf_path, progress_callback=progress_callback)
def convert_folder(input_dir, base_name=None):  # Make base_name optional
    pdf_files = sorted(
        f for f in input_dir.iterdir()
        if f.suffix.lower() == ".pdf"
    )

    todo_files = [f for f in pdf_files if f.name not in list_of_item]

    if not todo_files:
        console.log("[dark_magenta]All [italic #FF8C42]PDF files[/italic #FF8C42] are already converted, Nothing to do![/dark_magenta]")
        print(rainbow("its joever"))
        return

    print("\n[bold #74c7ec]PDFs queued for this conversion run:[/bold #74c7ec]")
    for pdf_file in todo_files:
        print(f"  [#FF8C42]-{pdf_file.name}[/#FF8C42]")
    print()

    groups = {}
    custom_group = console.input("[#51CF66]Enter[/#51CF66] [#e85850]custom[/#e85850] [#cf2c2f]group name[/#cf2c2f] [bright_black]for all[/bright_black] [#FF8C42]PDFs[/#FF8C42] listed above ([bright_yellow]X = exit, Enter = auto-detect[/bright_yellow]): ").strip()
    if custom_group.lower() == 'x':
        console.log("[#ee243e]Conversion is [strike]cancelled[/strike] by user[/#ee243e]")
        return

    for pdf_file in todo_files:
        if custom_group:
            group_name = custom_group
        else:
            # auto detect use intelligent grouping
            group_name = get_pdf_group_name(pdf_file)

        groups.setdefault(group_name, []).append(pdf_file)

    # Ask for base_name per group if no global base_name provided
    group_base_names = {}
    if base_name is None:
        console.print("\n[bold yellow] Name each group individually:[/bold yellow]\n")
        for group_name in groups.keys():
            console.print(f"[bold #eda90c]Group '{group_name}'[/bold #eda90c] contains:")
            for pdf in groups[group_name]:
                console.print(f"  [#FF8C42]-{pdf.name}[/#FF8C42]")
            for problem in validate_group_name(group_name):
                console.log(f"[dim yellow]Group sign: {problem}[/dim yellow]")
            suggestion = suggest_base_name(group_name)
            while True:
                custom_base = console.input(f"[bold cyan]Base name for group[/bold cyan] [bold #eda90c]'{group_name}'[/bold #eda90c] ([#74c7ec]max {MAX_BASE_NAME} chars[/#74c7ec], [bright_yellow]Enter = '{suggestion}'[/bright_yellow]): ").strip()
                if not custom_base:
                    custom_base = suggestion
                    if not custom_base:
                        console.log("[italic red]Error: name cannot be empty[/italic red]")
                        continue
                if len(custom_base) > MAX_BASE_NAME:
                    console.log(f"[bold bright_red]Error: name should not be more than {MAX_BASE_NAME} characters[/bold bright_red]")
                    continue
                safe = safe_base_name(custom_base)
                if safe != custom_base:
                    console.log(f"[dim yellow]Using '{safe}' (removed characters unsafe in file names).[/dim yellow]")
                group_base_names[group_name] = safe
                break
    else:
        # Use the same base_name for all groups
        for group_name in groups.keys():
            group_base_names[group_name] = base_name

    preview_structure(groups, group_base_names)  # Pass the base names dict

    confirm = console.input("[#b5e3fb]Proceed[/#b5e3fb] [#13c1dc]with the[/#13c1dc] [#2f54bc]convert?[/#2f54bc] [bold #e0160c]or delete[/bold #e0160c] ([bold #71bc18]Y[/bold #71bc18]/[#ffdb4f]N[/#ffdb4f]/[#ae0010]D[/#ae0010]): ").strip().lower()
    if confirm == "y":
        pass  # continue

    elif confirm == "d":
        while True:
            delete_item = console.input("\n[dim #71bc18]Enter the [#eceb4b]name[/#eceb4b] of the[/dim #71bc18] [#FF8C42]PDF[/#FF8C42] [bold #e0160c]to delete[/bold #e0160c] ([italic bright_yellow]X = exit, enter to stop[/italic bright_yellow]): ").strip()
            if delete_item.lower() == 'x':
                console.log("[#ee243e]Conversion is [strike]cancelled[/strike] by user[/#ee243e]")
                return
            if delete_item.lower() == '':
                break
            matches = []
            for group_name, group_pdfs in groups.items():
                for pdf in group_pdfs:
                    if delete_item.lower() in pdf.name.lower():
                        matches.append((group_name, pdf))
            
            if not matches:
                print(f"[bright_black]No [#FF8C42]PDF[/#FF8C42] matching '[bold #e0160c]{delete_item}[/bold #e0160c]' found in structure[/bright_black]")
                continue
            
            if len(matches) == 1:
                group_name, pdf = matches[0]
                groups[group_name].remove(pdf)
                print(f"[bold #e0160c]Deleted[/bold #e0160c] '[#FF8C42]{pdf.name}[/#FF8C42]' [#e0160c]from[/#e0160c] [bold #ae0010]group[/bold #ae0010] '[bold #eda90c]{group_name}[/bold #eda90c]'")
                if not groups[group_name]:
                    del groups[group_name]
                    del group_base_names[group_name]  # Also remove base name
            else:
                print(f"[underline dark_magenta]Multiple PDFs match[/underline dark_magenta]: '[bold #e0160c]{delete_item}[/bold #e0160c]'")
                # show all the matches
                for i, (group_name, pdf) in enumerate(matches, start=1):
                    print(f"{i}. [#FF8C42]{pdf.name}[/#FF8C42] ([#feeb4e]in[/#feeb4e] [bold #eda90c]{group_name}[/bold #eda90c])")
                choice_input = console.input("\n[dim #71bc18]Enter the [dark_magenta]numbers[/dark_magenta] in list[/dim #71bc18] [bold #e0160c]to delete[/bold #e0160c] [#FF8C42]PDF[/#FF8C42] ([bright_yellow]comma-separated[/bright_yellow]): ").strip()
                try:
                    choices = [int(x.strip()) for x in choice_input.split(',') if x.strip()]
                    
                    if all(1 <= c <= len(matches) for c in choices):
                        selected = [matches[c-1] for c in choices]
                        for group_name, pdf in selected:
                            groups[group_name].remove(pdf)
                            print(f"[bold #e0160c]Deleted[/bold #e0160c] '[#FF8C42]{pdf.name}[/#FF8C42]' [#e0160c]from[/#e0160c] [#ae0010]group[/#ae0010] '[bold #eda90c]{group_name}[/bold #eda90c]'")
                            if not groups[group_name]:
                                del groups[group_name]
                                del group_base_names[group_name]  # Also remove base name
                    else:
                        print("[#b43cb8]Invalid numbers[/#b43cb8]")
                except ValueError:
                    console.log("[#b43cb8]Please enter valid numbers separated by commas[/#b43cb8]")
            
            total_pdfs = sum(len(pdfs) for pdfs in groups.values())
            if total_pdfs == 0:
                print("[italic #FF8C42]All PDFs[/italic #FF8C42] were [bold #e0160c]Deleted[/bold #e0160c]")
                quit()
    else:
        console.log("[#ee243e]Conversion is [strike]cancelled[/strike] by user[/#ee243e]")
        return

    # Optional parallel extraction (AWB_WORKERS>1): do the slow PDF work up
    # front, then write files in exactly the same order as before.
    extracted = {}
    workers = int(os.environ.get("AWB_WORKERS", "1") or "1")
    if workers > 1:
        pending = [pdf for pdfs in groups.values() for pdf in pdfs if pdf.name not in list_of_item]
        if len(pending) > 1:
            console.log(f"[dim]Extracting {len(pending)} PDF(s) with {workers} worker(s)...[/dim]")
            extracted = extract_many(pending, workers=workers)

    for group_name, group_pdfs in groups.items():
        output_path = DATA_REPO_DIR / group_name
        output_path.mkdir(parents=True, exist_ok=True)
        print(f"\n[italic bright_black]Processing group[italic bright_black]: '[#eda90c]{group_name}[/#eda90c]' [#eceb4b]to Folder[#eceb4b]: [#df8ec1]{output_path}[/#df8ec1]")
        
        # Use the specific base_name for this group
        group_base = group_base_names[group_name]
        
        # Start after the highest existing volume so a rerun never
        # overwrites an earlier part, and only consume a number for a
        # book that actually gets written.
        volume_num = next_volume_number(output_path, group_base)

        for pdf_file in group_pdfs:
            if pdf_file.name in list_of_item:
                print(f"[yellow][SKIP] [#FF8C42]{pdf_file.name}[/#FF8C42] already converted[/yellow]")
                continue

            txt_filename = f"{group_base} V{volume_num}P.txt"
            txt_path = output_path / txt_filename

            print(f"[italic #314fdd]Converting[/italic #314fdd] '[#FF8C42]{pdf_file.name}[/#FF8C42]' [#2042a3]to[/#2042a3] '[#00D9FF]{txt_filename}[/#00D9FF]'")

            extracted_text = extracted.get(pdf_file) or pdf_to_text(pdf_file)
            cleaned_text = clean_text(extracted_text)
            final_text = limit_blank_lines(cleaned_text, max_blank=1)
            report = validate_text(final_text)
            for summary_line in format_report(report):
                console.log(f"[dim]{summary_line}[/dim]")

            leftover = find_leftover_gutenberg_mentions(final_text)
            if leftover:
                console.log(f"[bold yellow]Warning:[/bold yellow] '{txt_filename}' still mentions 'Gutenberg' {len(leftover)} time(s) after cleaning -- review before publishing:")
                for line in leftover[:5]:
                    console.log(f"  [dim]{line[:100]}[/dim]")

            atomic_write_text(txt_path, final_text)

            # update the list
            with SAVED_LIST_PATH.open("a", encoding="utf-8") as file:
                file.write(pdf_file.name + "\n")
            list_of_item.append(pdf_file.name)
            volume_num += 1
    console.log("[italic #ffa6c4]Conversion complete![/italic #ffa6c4]")
    print(rainbow("we are so barrack"))

    # Rebuild the manifest and offer to publish it, now that new .txt files exist.
    publish_to_github(DATA_REPO_DIR)

def main():
    input_dir = input_folder.resolve()
    print(Panel.fit(rainbow("Oehrasa")))
    ensure_data_repo_exists()
    read_to_file()
    pdf_files = sorted(f for f in input_dir.iterdir() if f.suffix.lower() == ".pdf")
    todo_files = [f for f in pdf_files if f.name not in list_of_item]

    if not todo_files:
        print("[dark_magenta]All PDF files are already converted, Nothing to do![/dark_magenta]")
        print(rainbow("its joever"))
        return

    # Ask if individual naming or global naming
    naming_choice = console.input("[bold yellow]Name each group individually?[/bold yellow] ([bold green]Y[/bold green]/[bold red]n[/bold red]): ").strip().lower()

    if naming_choice == 'y':
        convert_folder(input_dir, base_name=None)  # Individual naming
    else:
        base_name = get_base_name(todo_files)  # Global naming, shows what it applies to
        convert_folder(input_dir, base_name)

if __name__ == "__main__":
    try:
        main()
    finally:
        # Debug artifact only -- written here instead of at import time so
        # importing pdfcon (e.g. from gutenberg_scraper.py) has no side effects.
        console.save_html(str(SCRIPT_DIR / "fuckywucky.html"))