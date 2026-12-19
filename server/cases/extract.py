"""Getting the text out. Module 2: mechanical, not AI.

The governing idea, from the modules document, removes a whole class of work:

    "The student reads the original PDF. We serve the uploaded file in a viewer,
    exactly as it is. Everything in this module and the next exists so the AI
    can understand the case — not so we can rebuild it for a human."

So nothing here tries to reproduce layout, fonts or figure placement. It only
has to make the content machine-readable, and let the teacher confirm we got it
right.

**From this point the case text is untrusted input.** A PDF can contain text
that looks like instructions. Nothing in this module puts case text into a
prompt; the compiler does, and it wraps it.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from server.logger import get_logger

logger = get_logger("cases.extract")

# Below this many characters per page on average, the text layer is not worth
# having and the pages are read as images instead. The modules document's
# number.
SCAN_THRESHOLD_CHARS_PER_PAGE = 200

# Rendering above the page's natural size helps the model read small print in
# an exhibit. 2x is the point where quality stops improving faster than size.
PAGE_IMAGE_SCALE = 2.0


@dataclass
class ExtractedPage:
    number: int
    text: str
    image_png: bytes | None = None


@dataclass
class Extraction:
    pages: list[ExtractedPage] = field(default_factory=list)
    # True when the text layer was too thin to use. The teacher is told,
    # because it means checking the parse harder.
    from_scan: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n\n".join(f"[page {p.number}]\n{p.text}" for p in self.pages if p.text)

    @property
    def page_count(self) -> int:
        return len(self.pages)


# ------------------------------------------------------------- normalisation

_LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl"}
_QUOTES = {"‘": "'", "’": "'", "“": '"', "”": '"',
           "–": "-", "—": "—", " ": " "}


def normalise(text: str) -> str:
    """Ligatures, smart quotes and stray control characters.

    Not cosmetic: a model asked to quote a figure back will quote whatever it
    was given, and 'ﬁnancial' with a ligature does not match 'financial' when
    the teacher checks the exhibit.
    """
    for source, replacement in {**_LIGATURES, **_QUOTES}.items():
        text = text.replace(source, replacement)
    text = unicodedata.normalize("NFKC", text)
    text = "".join(ch for ch in text if ch == "\n" or ch == "\t" or not unicodedata.category(ch).startswith("C"))
    return re.sub(r"[ \t]+", " ", text)


def strip_repeated_lines(pages: list[ExtractedPage]) -> list[str]:
    """Remove running heads, footers and copyright lines.

    A licensed case repeats its publisher's copyright notice on every page.
    Left in, it is the single most repeated string in the material, and a model
    asked what the case says will faithfully report it.

    A line appearing on more than half the pages is treated as furniture. Short
    lines only: a sentence repeating that often is itself notable.
    """
    if len(pages) < 4:
        return []
    counts: dict[str, int] = {}
    for page in pages:
        for line in {ln.strip() for ln in page.text.split("\n") if 0 < len(ln.strip()) <= 90}:
            counts[line] = counts.get(line, 0) + 1

    threshold = len(pages) / 2
    furniture = {line for line, n in counts.items() if n > threshold}
    if not furniture:
        return []

    for page in pages:
        page.text = "\n".join(
            ln for ln in page.text.split("\n") if ln.strip() not in furniture
        )
    return sorted(furniture)


def looks_interleaved(text: str) -> bool:
    """Whether a two-column layout has come out scrambled.

    The symptom the modules document names: "lots of short broken lines". A
    column read across the gutter produces many lines well under a normal
    measure, because each is half a line of prose.
    """
    lines = [ln for ln in text.split("\n") if ln.strip()]
    if len(lines) < 25:
        return False
    short = sum(1 for ln in lines if len(ln.strip()) < 35)
    return short / len(lines) > 0.6


# ---------------------------------------------------------------------- PDF

def extract_pdf(blob: bytes, *, render_images: bool = True) -> Extraction:
    """Per page, with page numbers kept.

    Page numbers matter later: the parse-review screen shows the teacher what
    the AI read **beside the original page**, and "page 7" has to mean the same
    thing on both sides.
    """
    import fitz

    out = Extraction()
    document = fitz.open(stream=blob, filetype="pdf")
    try:
        for index in range(document.page_count):
            page = document.load_page(index)
            text = normalise(page.get_text("text") or "")

            if looks_interleaved(text):
                # A layout-aware second pass, which handles columns far better
                # at the cost of being slower and noisier on simple pages.
                blocks = page.get_text("blocks") or []
                blocks.sort(key=lambda b: (round(b[1], 1), round(b[0], 1)))
                candidate = normalise("\n".join(b[4] for b in blocks if len(b) > 4 and b[4]))
                if candidate and not looks_interleaved(candidate):
                    text = candidate
                    out.notes.append(f"Page {index + 1} was re-read for a multi-column layout.")

            image = None
            if render_images:
                pixmap = page.get_pixmap(matrix=fitz.Matrix(PAGE_IMAGE_SCALE, PAGE_IMAGE_SCALE))
                image = pixmap.tobytes("png")

            out.pages.append(ExtractedPage(number=index + 1, text=text.strip(), image_png=image))
    finally:
        document.close()

    removed = strip_repeated_lines(out.pages)
    if removed:
        out.notes.append(
            f"Removed {len(removed)} line(s) repeating on most pages (running heads, "
            "footers or a copyright notice)."
        )

    total = sum(len(p.text) for p in out.pages)
    if out.page_count and total / out.page_count < SCAN_THRESHOLD_CHARS_PER_PAGE:
        out.from_scan = True
        out.notes.append(
            f"This document averages {total // max(out.page_count, 1)} characters a page, so its "
            "text layer is not usable. The pages will be read as images instead, and the parse "
            "is worth checking harder."
        )
    return out


# --------------------------------------------------------------------- DOCX

def extract_docx(blob: bytes) -> Extraction:
    """Paragraphs and tables, in body order.

    **In body order specifically.** python-docx exposes ``paragraphs`` and
    ``tables`` as separate collections, and reading them in turn puts every
    exhibit at the end, detached from the text that introduces it. Walking the
    body element keeps an exhibit where the case put it.

    There is no vision pass for a DOCX: there is nothing to look at. The
    teacher is told so on the review screen, because a chart embedded as an
    image in a Word file is one thing we genuinely cannot read.
    """
    import io

    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = docx.Document(io.BytesIO(blob))
    parts: list[str] = []

    for child in document.element.body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            text = Paragraph(child, document).text.strip()
            if text:
                parts.append(normalise(text))
        elif tag == "tbl":
            parts.append(_table_to_markdown(Table(child, document)))

    out = Extraction()
    # A Word file has no pages until it is laid out, and inventing page breaks
    # would make "page 7" mean nothing. One page, honestly.
    out.pages.append(ExtractedPage(number=1, text="\n\n".join(p for p in parts if p)))
    out.notes.append(
        "Word documents have no fixed pages, so this is held as a single page. Exhibits that "
        "are pictures rather than tables cannot be read from a Word file."
    )
    return out


def _table_to_markdown(table) -> str:
    """An exhibit table, as markdown the model can reason over.

    Markdown rather than prose because the relationships between the cells are
    the content: in the Uber case the charging-access row of Exhibit 2 is the
    whole argument, and that only survives if the rows and columns do.
    """
    rows = []
    for row in table.rows:
        rows.append([normalise(cell.text).strip().replace("\n", " ").replace("|", r"\|")
                     for cell in row.cells])
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    out = ["| " + " | ".join(rows[0]) + " |",
           "| " + " | ".join(["---"] * width) + " |"]
    out.extend("| " + " | ".join(r) + " |" for r in rows[1:])
    return "\n".join(out)


def extract(blob: bytes, source_format: str) -> Extraction:
    """Dispatch on what the case was stored as.

    Uploads are PDF-only now, so the DOCX arm is reached only by re-parsing a
    case that was uploaded before that rule. It stays for exactly that.
    """
    return extract_pdf(blob) if source_format == "pdf" else extract_docx(blob)
