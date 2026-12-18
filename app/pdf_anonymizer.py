"""
PDF anonymization with the least processing that does the job.

Tier 1, pages that already contain text (most PDFs made by a computer):
    docling-parse (Docling's own PDF parser, a C++ library, no AI models) reads the words
    and their positions. Only word cells are built; lines, shapes and images are skipped.
    The text goes through the same detectors as the app, and PyMuPDF applies real
    redactions: the characters are removed from the file, not just covered.

Tier 2, scanned pages (images without a text layer), only if there are any:
    the full Docling pipeline runs with OCR on those pages only (page_range), with table
    structure off and a limited number of CPU threads. Docling is imported only at this
    point, so it costs nothing when every page has text. Its models are downloaded once,
    on first use, and work offline afterwards.

The original layout is kept. Metadata, attachments, JavaScript, links and form values are
removed from the output.
"""

from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pymupdf

from engine import Anonymizer, Pseudonyms, display_label, load_config

MIN_CHARS_FOR_TEXT_PAGE = 20  # fewer extracted characters than this = treat as scanned

# colours (RGB 0-1)
BLACK = (0, 0, 0)
LIGHT = (0.93, 0.94, 0.97)
INK = (0.09, 0.13, 0.2)


@dataclass
class Word:
    text: str
    rect: pymupdf.Rect  # in PyMuPDF page coordinates
    start: int = 0  # offsets in the reconstructed page text
    end: int = 0


# --------------------------------------------------------------------------- #
# Coordinates
# --------------------------------------------------------------------------- #
def _to_pymupdf_rect(rect, display_height: float, page: pymupdf.Page) -> pymupdf.Rect:
    """Docling boxes are in the displayed (rotated) page, relative to the crop box.
    PyMuPDF wants unrotated page coordinates, also relative to the crop box.
    `rect` is a docling BoundingRectangle (four corners)."""
    xs = (rect.r_x0, rect.r_x1, rect.r_x2, rect.r_x3)
    ys = (rect.r_y0, rect.r_y1, rect.r_y2, rect.r_y3)
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    if str(getattr(rect.coord_origin, "value", rect.coord_origin)).upper() == "BOTTOMLEFT":
        y0, y1 = display_height - y1, display_height - y0
    r = pymupdf.Rect(x0, y0, x1, y1)
    if page.rotation:
        r = r * page.derotation_matrix
    return r


# --------------------------------------------------------------------------- #
# Extraction quality
# --------------------------------------------------------------------------- #
_GLYPH_NAME = re.compile(r"[a-z]\d{2,3}")


def looks_garbled(words: list[Word]) -> bool:
    """docling-parse cannot decode some fonts (e.g. LaTeX Type 1 fonts without a Unicode map)
    and returns symbols such as '❘❡❧' or glyph names such as 'a116'. Detect that, so the page
    is read again with PyMuPDF instead of silently finding nothing."""
    chars = "".join(w.text for w in words)
    if not chars:
        return False
    bad = sum(1 for c in chars if unicodedata.category(c) in ("So", "Co", "Cn", "Cs") or c == "\ufffd")
    glyph_names = sum(1 for w in words if _GLYPH_NAME.search(w.text))
    return bad / len(chars) > 0.05 or glyph_names > max(3, 0.1 * len(words))


def pymupdf_words(page: pymupdf.Page) -> list[Word]:
    """Words straight from PyMuPDF (already in its own coordinates)."""
    return [Word(w[4], pymupdf.Rect(w[:4])) for w in page.get_text("words") if w[4].strip()]


# --------------------------------------------------------------------------- #
# Text reconstruction
# --------------------------------------------------------------------------- #
_BULLET_START = re.compile(r"^(?:[^\w\s]|\d+[.)]|[a-z][.)])$")


def _layout_text(words: list[Word]) -> str:
    """Order words into lines (top to bottom, left to right), record each word's offsets and
    rebuild the text the way it was written:
    - lines of a wrapped paragraph are joined with a space, so a name split across two lines
      ("Mariana Alves / Ferreira") is still one name;
    - a word broken by a hyphen at the line end is joined back;
    - cells that touch (no visible gap) are joined without a space ("…gmail.co" + "m");
    - list items, fields and short lines keep their line break.
    """
    if not words:
        return ""
    words.sort(key=lambda w: (w.rect.y0, w.rect.x0))
    lines: list[list[Word]] = []
    for w in words:
        h = max(1.0, w.rect.height)
        if lines:
            last = lines[-1]
            ref = sum(x.rect.y0 + x.rect.height / 2 for x in last) / len(last)
            if abs((w.rect.y0 + h / 2) - ref) < 0.5 * h:
                last.append(w)
                continue
        lines.append([w])
    for line in lines:
        line.sort(key=lambda w: w.rect.x0)
    right_edge = max(line[-1].rect.x1 for line in lines)

    def separator(prev: list[Word], nxt: list[Word]) -> str:
        last, first = prev[-1], nxt[0]
        h = max(1.0, last.rect.height)
        gap = first.rect.y0 - last.rect.y1
        if gap > 1.2 * h or _BULLET_START.match(first.text) or first.text.endswith(":"):
            return "\n"
        if last.text.endswith("-") and first.text[:1].islower():
            return ""  # hyphenated word
        wrapped = last.rect.x1 >= right_edge - 3 * h  # the line ran to the right margin
        if wrapped and not last.text.endswith((".", ":", ";", "!", "?")):
            return " "
        return "\n"

    seps = [separator(lines[i], lines[i + 1]) for i in range(len(lines) - 1)]
    for i, sep in enumerate(seps):
        if sep == "":  # "nú-" + "mero" -> "número" (the box still covers the hyphen)
            lines[i][-1].text = lines[i][-1].text[:-1]

    parts, pos = [], 0
    for li, line in enumerate(lines):
        for wi, w in enumerate(line):
            if wi:
                prev = line[wi - 1]
                touching = w.rect.x0 - prev.rect.x1 < 0.12 * max(1.0, w.rect.height)
                sep = "" if touching else " "
                parts.append(sep)
                pos += len(sep)
            w.start, w.end = pos, pos + len(w.text)
            parts.append(w.text)
            pos = w.end
        if li < len(lines) - 1:
            sep = seps[li]
            parts.append(sep)
            pos += len(sep)
    words[:] = [w for line in lines for w in line]
    return "".join(parts)


def _rects_for_span(words: list[Word], start: int, end: int) -> list[pymupdf.Rect]:
    """Boxes covering text[start:end]; consecutive words on one line are merged.
    A word only partly inside the span is covered proportionally (OCR lines are long)."""
    rects: list[pymupdf.Rect] = []
    for w in words:
        if w.end <= start or w.start >= end:
            continue
        r = pymupdf.Rect(w.rect)
        n = max(1, w.end - w.start)
        if start > w.start or end < w.end:
            a = max(0, start - w.start) / n
            b = min(n, end - w.start) / n
            r = pymupdf.Rect(r.x0 + r.width * a, r.y0, r.x0 + r.width * b, r.y1)
        if rects and abs(rects[-1].y0 - r.y0) < 0.5 * r.height and r.x0 - rects[-1].x1 < 2 * r.height:
            rects[-1] |= r
        else:
            rects.append(r)
    return [r + (0, -1, 0, 1) for r in rects]  # vertical margin only: never touch neighbours


# --------------------------------------------------------------------------- #
# Redaction
# --------------------------------------------------------------------------- #
def _redact(page: pymupdf.Page, words: list[Word], text: str, anonymizer: Anonymizer, mode: str,
            pseudonyms: Pseudonyms, counts: dict, sources=None) -> int:
    entities = anonymizer.engine.detect(text, sources)
    redacted: list[pymupdf.Rect] = []
    inserted: set[str] = set()
    for e in entities:
        rects = _rects_for_span(words, e.start, e.end)
        if not rects:
            continue
        label = anonymizer.replacement(e.entity_type, text[e.start:e.end], mode, pseudonyms)
        key = label.strip("[]").rsplit("_", 1)[0] if mode == "pseudo" else label.strip("[]")
        counts[key] = counts.get(key, 0) + 1
        redacted.extend(rects)
        inserted.add(label)
        for i, r in enumerate(rects):
            if mode == "pseudo":
                show = label if i == 0 else None
                size = 0
                if show:
                    width_at_1pt = pymupdf.get_text_length(show, fontname="helv", fontsize=1) or 1
                    size = min(r.height * 0.75, (r.width - 2) / width_at_1pt)
                    if size < 4:  # does not fit: keep the box, skip the text
                        show, size = None, 0
                page.add_redact_annot(r, text=show, fontname="helv", fontsize=size or 6,
                                      fill=LIGHT, text_color=INK, cross_out=False)
            else:
                page.add_redact_annot(r, fill=BLACK, cross_out=False)
    page.apply_redactions(
        images=pymupdf.PDF_REDACT_IMAGE_PIXELS,  # also blank pixels under the box (scans)
        graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,  # keep table lines and drawings
        text=pymupdf.PDF_REDACT_TEXT_REMOVE,
    )
    return len(entities) + _verify(page, anonymizer, mode, pseudonyms, counts, redacted, inserted)


VERIFY_SOURCES = ("patterns", "fields", "secrets", "context", "gazetteer")


def _verify(page: pymupdf.Page, anonymizer: Anonymizer, mode: str, pseudonyms: Pseudonyms,
            counts: dict, redacted: list[pymupdf.Rect], inserted: set[str]) -> int:
    """Second, cheap pass on what is left on the page after redaction (read by PyMuPDF):
    - anything the fast detectors still find is redacted;
    - fragments glued to a redaction box (e.g. the last letter of an e-mail that ran past the
      margin) are redacted too."""
    words = [w for w in pymupdf_words(page) if w.text not in inserted]
    if not words:
        return 0
    text = _layout_text(words)
    found = anonymizer.engine.detect(text, VERIFY_SOURCES)
    extra = 0
    for e in found:
        for r in _rects_for_span(words, e.start, e.end):
            page.add_redact_annot(r, fill=BLACK if mode != "pseudo" else LIGHT, cross_out=False)
        label = display_label(e.entity_type)
        counts[label] = counts.get(label, 0) + 1
        extra += 1
    for w in words:
        for r in redacted:
            same_line = abs((w.rect.y0 + w.rect.y1) / 2 - (r.y0 + r.y1) / 2) < 0.5 * max(1.0, r.height)
            if same_line and (0 <= w.rect.x0 - r.x1 < 1.0 or 0 <= r.x0 - w.rect.x1 < 1.0):
                page.add_redact_annot(w.rect + (0, -1, 0, 1), fill=BLACK if mode != "pseudo" else LIGHT,
                                      cross_out=False)
                extra += 1
                break
    if extra:
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                              graphics=pymupdf.PDF_REDACT_LINE_ART_NONE, text=pymupdf.PDF_REDACT_TEXT_REMOVE)
    return extra


# --------------------------------------------------------------------------- #
# Tier 1: text pages via docling-parse
# --------------------------------------------------------------------------- #
def _parse_text_pages(src: Path, password: str | None):
    """Yields (page_index_0_based, [Word]) using Docling's parser with only word cells."""
    from docling_parse.pdf_parser import ContentConfig, ContentLevel, DoclingPdfParser

    config = ContentConfig(
        char_cells_content_level=ContentLevel.COMPUTE,  # needed to build words, not kept
        word_cells_content_level=ContentLevel.COMPUTE_AND_MATERIALIZE,
        line_cells_content_level=ContentLevel.SKIP,
        shapes_content_level=ContentLevel.SKIP,
        bitmaps_content_level=ContentLevel.SKIP,
        include_bitmap_bytes=False,
    )
    pdoc = DoclingPdfParser(loglevel="fatal").load(src, lazy=True, password=password, content_config=config)
    try:
        for page_no, seg in pdoc.iterate_pages(content_config=config):
            yield page_no - 1, seg
            pdoc.unload_pages((page_no, page_no + 1)) if hasattr(pdoc, "unload_pages") else None
    finally:
        pdoc.unload()


# --------------------------------------------------------------------------- #
# Tier 2: scanned pages via Docling OCR
# --------------------------------------------------------------------------- #
def docling_available() -> bool:
    try:
        import docling  # noqa: F401
        return True
    except ImportError:
        return False


def _ocr_pages(src: Path, page_numbers_1based: list[int], threads: int):
    """Runs Docling with OCR only on the given pages. Yields (page_index_0_based, size, cells)."""
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, RapidOcrOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    try:
        from docling.datamodel.accelerator_options import AcceleratorOptions
    except ImportError:  # older Docling
        from docling.datamodel.pipeline_options import AcceleratorOptions

    def ocr_options():
        for lang in (["pt"], ["latin"], None):
            try:
                opts = RapidOcrOptions(lang=lang) if lang else RapidOcrOptions()
                break
            except Exception:  # noqa: BLE001
                continue
        try:
            from docling.datamodel.pipeline_options import OcrMode
            opts.mode = OcrMode.FULL_PAGE
        except Exception:  # noqa: BLE001
            opts.force_full_page_ocr = True
        return opts

    options = PdfPipelineOptions(
        do_ocr=True,
        do_table_structure=False,  # tables are not needed to find words: big saving
        ocr_options=ocr_options(),
        generate_page_images=False,
        accelerator_options=AcceleratorOptions(num_threads=threads, device="cpu"),
    )
    converter = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})

    # contiguous runs of pages -> one conversion each
    runs, run = [], []
    for n in sorted(page_numbers_1based):
        if run and n != run[-1] + 1:
            runs.append(run)
            run = []
        run.append(n)
    if run:
        runs.append(run)

    for run in runs:
        result = converter.convert(src, page_range=(run[0], run[-1]), raises_on_error=False)
        for page in result.pages:
            cells = page.parsed_page.textline_cells if page.parsed_page is not None else []
            ocr_cells = [c for c in cells if getattr(c, "from_ocr", False)] or cells
            yield page.page_no - 1, page.size, ocr_cells


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #
def anonymize_pdf(src, dst, anonymizer: Anonymizer, mode: str = "total",
                  progress: Callable[[int, int, str], None] | None = None,
                  password: str | None = None) -> dict:
    """Anonymize `src` into `dst`. Returns a report (pages, OCR use, counts, mapping)."""
    t0 = time.perf_counter()
    src, dst = Path(src), Path(dst)
    cfg = load_config().get("pdf", {})
    min_chars = int(cfg.get("min_chars_for_text_page", MIN_CHARS_FOR_TEXT_PAGE))
    use_ocr = bool(cfg.get("use_docling_ocr", True))
    threads = int(cfg.get("ocr_threads", 2))
    # fast mode: skip the statistical NER (spaCy), about half the time per page
    sources = tuple(s for s in anonymizer.engine.sources if not s.startswith("spacy")) \
        if cfg.get("fast_mode") else None

    doc = pymupdf.open(src)
    if doc.needs_pass and not doc.authenticate(password or ""):
        raise ValueError("O PDF está protegido por senha.")
    total = doc.page_count
    pseudonyms = Pseudonyms()
    counts: dict[str, int] = {}
    report = {"pages": total, "text_pages": 0, "ocr_pages": 0, "unprocessed_pages": [], "entities": 0,
              "extractor": {"docling-parse": 0, "pymupdf": 0}}

    def tick(i, msg):
        if progress:
            progress(i, total, msg)

    # Tier 1
    scanned: list[int] = []
    for idx, seg in _parse_text_pages(src, password):
        page = doc[idx]
        tick(idx, f"Lendo página {idx + 1} de {total}")
        dim = seg.dimension
        display_h = abs(dim.crop_bbox.t - dim.crop_bbox.b) if hasattr(dim, "crop_bbox") else page.rect.height
        words = [Word(c.text, _to_pymupdf_rect(c.rect, display_h, page))
                 for c in seg.word_cells if c.text.strip()]
        if looks_garbled(words):
            words = pymupdf_words(page)
            report["extractor"]["pymupdf"] += 1
        else:
            report["extractor"]["docling-parse"] += 1
        if sum(len(w.text) for w in words) < min_chars:
            if page.get_images(full=False) or not words:
                scanned.append(idx)
                if not page.get_images(full=False) and not words:
                    scanned.pop()  # blank page: nothing to do
                continue
        text = _layout_text(words)
        report["entities"] += _redact(page, words, text, anonymizer, mode, pseudonyms, counts, sources)
        report["text_pages"] += 1

    # Tier 2
    if scanned:
        if use_ocr and docling_available():
            tick(scanned[0], f"Reconhecendo texto em {len(scanned)} página(s) escaneada(s)…")
            done = set()
            try:
                for idx, size, cells in _ocr_pages(src, [i + 1 for i in scanned], threads):
                    page = doc[idx]
                    words = [Word(c.text, _to_pymupdf_rect(c.rect, size.height, page))
                             for c in cells if c.text.strip()]
                    text = _layout_text(words)
                    report["entities"] += _redact(page, words, text, anonymizer, mode, pseudonyms, counts, sources)
                    report["ocr_pages"] += 1
                    done.add(idx)
                    tick(idx, f"Página escaneada {idx + 1} anonimizada")
            except Exception as exc:  # noqa: BLE001
                report["ocr_error"] = f"{type(exc).__name__}: {exc}"
            report["unprocessed_pages"] = [i + 1 for i in scanned if i not in done]
        else:
            report["unprocessed_pages"] = [i + 1 for i in scanned]
            report["ocr_missing"] = not docling_available()

    tick(total, "Salvando")
    doc.scrub(hidden_text=False)  # metadata, attachments, JavaScript, links, form values
    doc.save(dst, garbage=4, deflate=True, clean=True)
    doc.close()

    report["counts"] = counts
    report["mapping"] = dict(pseudonyms.mapping) if mode == "pseudo" else {}
    report["seconds"] = round(time.perf_counter() - t0, 2)
    return report
