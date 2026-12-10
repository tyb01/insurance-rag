"""PDF parsing (with OCR fallback), cleaning and token-based chunking."""
import re

import pymupdf

MIN_WORDS_BEFORE_OCR = 20
HEADING = re.compile(r"^(section\b.*|part\s+[ivx\d]+\b.*|[A-Z][A-Z &/,'()\-]{4,70}:?)$", re.IGNORECASE)


class InvalidDocument(Exception):
    """Permanent failure: retrying will not help."""


def _is_heading(line):
    if len(line) > 80 or line.endswith("."):
        return False
    if line.lower().startswith(("section ", "part ")):
        return True
    return line.isupper() and bool(HEADING.match(line))


def parse_pdf(data: bytes):
    """Return [(page_number, text, used_ocr)]."""
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise InvalidDocument(f"cannot open PDF: {exc}") from exc
    if not doc.is_pdf or doc.needs_pass or doc.page_count == 0:
        raise InvalidDocument("not a readable, unencrypted PDF")
    pages = []
    for number, page in enumerate(doc, start=1):
        text, used_ocr = page.get_text("text", sort=True), False
        if len(text.split()) < MIN_WORDS_BEFORE_OCR and page.get_images():
            textpage = page.get_textpage_ocr(language="eng", dpi=300, full=True)
            text, used_ocr = page.get_text("text", textpage=textpage, sort=True), True
        pages.append((number, text, used_ocr))
    if not any(t.strip() for _, t, _ in pages):
        raise InvalidDocument("no extractable text")
    return pages


def clean_pages(pages):
    """Normalise whitespace and mark section headings. Returns (text, page_spans, section_spans)."""
    parts, page_spans, section_spans, pos = [], [], [], 0
    section = "General"
    section_spans.append((0, section))
    for number, raw, _ in pages:
        page_spans.append((pos, number))
        raw = raw.replace("­", "")
        raw = re.sub(r"(\w)-\n(\w)", r"\1\2", raw)
        for line in raw.splitlines():
            line = re.sub(r"\s+", " ", line).strip()
            if not line or re.fullmatch(r"(page\s*)?\d+(\s*(of|/)\s*\d+)?", line, re.IGNORECASE):
                continue
            if _is_heading(line):
                section = line.rstrip(":")
                section_spans.append((pos, section))
            parts.append(line + "\n")
            pos += len(line) + 1
    return "".join(parts), page_spans, section_spans


def _value_at(spans, offset):
    value = spans[0][1]
    for start, v in spans:
        if start > offset:
            break
        value = v
    return value


def chunk_document(pages, tokenizer, chunk_size, overlap_pct):
    """Split into windows of chunk_size tokens with overlap_pct % overlap."""
    if chunk_size <= 0 or not 0 <= overlap_pct < 100:
        raise ValueError("invalid chunk settings")
    text, page_spans, section_spans = clean_pages(pages)
    offsets = tokenizer.encode(text, add_special_tokens=False).offsets
    step = max(1, chunk_size - chunk_size * overlap_pct // 100)
    chunks = []
    for first in range(0, len(offsets), step):
        window = offsets[first:first + chunk_size]
        start, end = window[0][0], window[-1][1]
        body = text[start:end].strip()
        if body:
            chunks.append({
                "chunk_index": len(chunks),
                "text": body,
                "token_count": len(window),
                "page": _value_at(page_spans, start),
                "page_end": _value_at(page_spans, max(start, end - 1)),
                "section": _value_at(section_spans, start),
            })
        if first + chunk_size >= len(offsets):
            break
    return chunks
