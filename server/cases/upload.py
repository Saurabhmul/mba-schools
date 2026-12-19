"""Accepting a case document.

Module 1. Everything here happens before a single byte is stored, because the
cheapest refusal is the one that never touched the store.

**The type check reads the file header, not the extension.** An extension is a
claim the uploader makes; the first bytes are what the parser will actually
meet.

**A password-protected PDF is detected and named.** The modules document lists
it first among what can go wrong, and "parse failed" is a useless thing to tell
a professor holding a file that opens fine on their laptop.

**A PDF is the only format taken.** A Word file has no pages until something
lays it out, so it arrives as a single page with no images to look at: no real
page numbers to cite, and no vision pass over an exhibit that is a picture
rather than a table. Exporting to PDF takes one menu item and is the difference
between an exhibit being read and being lost, so the refusal happens here
rather than halfway through a parse. Cases uploaded as Word before this still
open and still re-parse; only new uploads are held to PDF.
"""
from __future__ import annotations

from dataclasses import dataclass

from server import config

PDF = "pdf"

# A PDF announces itself in its first bytes. A Word file is a ZIP, so its magic
# is PK\x03\x04 -- the check below opens the zip and looks for Word's own parts,
# because naming the format is what makes the refusal actionable.
_PDF_MAGIC = b"%PDF-"
_ZIP_MAGIC = b"PK\x03\x04"


@dataclass(frozen=True)
class UploadProblem:
    """A refusal, in words the teacher can act on.

    ``code`` is for the UI; ``message`` is what a professor reads. Nothing here
    says "invalid file".
    """
    code: str
    message: str


def detect_format(blob: bytes, filename: str) -> tuple[str | None, UploadProblem | None]:
    """The real format, from the bytes. Returns (format, problem)."""
    if blob.startswith(_PDF_MAGIC):
        return PDF, None

    if blob.startswith(_ZIP_MAGIC):
        # A .docx is a zip containing word/document.xml. A .pptx or an ordinary
        # archive is also a zip, and would otherwise sail through. Telling the
        # two apart costs one zip listing and buys a refusal that says which
        # menu item to use.
        import io
        import zipfile
        try:
            with zipfile.ZipFile(io.BytesIO(blob)) as archive:
                names = set(archive.namelist())
        except zipfile.BadZipFile:
            return None, UploadProblem(
                "unreadable", "That file could not be opened. It may have been damaged in transit."
            )
        if "word/document.xml" in names:
            return None, UploadProblem(
                "word_document",
                "That is a Word document, and this lab takes a PDF. In Word, use File › Save "
                "As (or Export) and choose PDF, then upload that — it also keeps the page "
                "numbers your students will cite, and lets the exhibits be read as pictures.",
            )
        return None, UploadProblem(
            "wrong_office_format",
            "That looks like an Office file, but not a case document. Upload the case as a PDF.",
        )

    pretty = filename.rsplit(".", 1)[-1].lower() if "." in filename else "file"
    return None, UploadProblem(
        "unsupported_type",
        f"This lab takes a PDF. That one is a .{pretty} whatever it is named — the check "
        "reads the file itself, not its extension.",
    )


def check_size(blob: bytes) -> UploadProblem | None:
    cap = config.case_max_upload_mb()
    if len(blob) > cap * 1024 * 1024:
        return UploadProblem(
            "too_large",
            f"That file is {len(blob) / (1024 * 1024):.0f} MB and the limit is {cap} MB. "
            "If it contains scanned images, a text-based PDF will be smaller and will also "
            "parse far better.",
        )
    if not blob:
        return UploadProblem("empty", "That file is empty.")
    return None


def check_pdf_readable(blob: bytes) -> UploadProblem | None:
    """Open the PDF and say what is wrong, specifically.

    Three outcomes a teacher needs told apart: encrypted, corrupt, and simply
    very long.
    """
    import fitz

    try:
        document = fitz.open(stream=blob, filetype="pdf")
    except Exception:  # noqa: BLE001 - the library raises several types
        return UploadProblem(
            "unreadable",
            "That PDF could not be opened. It may be damaged, or it may have been produced by "
            "something unusual — try re-exporting it.",
        )

    try:
        if document.needs_pass:
            return UploadProblem(
                "password_protected",
                "That PDF is password-protected, so its text cannot be read. Open it, save an "
                "unprotected copy, and upload that.",
            )
        cap = config.case_max_pages()
        if document.page_count > cap:
            return UploadProblem(
                "too_many_pages",
                f"That document is {document.page_count} pages and the limit is {cap}. A case "
                "this long is usually a whole coursepack — upload just the case itself.",
            )
        if document.page_count == 0:
            return UploadProblem("empty", "That PDF has no pages in it.")
    finally:
        document.close()
    return None


def validate(blob: bytes, filename: str) -> tuple[str | None, UploadProblem | None]:
    """Everything, in the cheapest order. Returns (format, problem)."""
    problem = check_size(blob)
    if problem:
        return None, problem

    source_format, problem = detect_format(blob, filename)
    if problem:
        return None, problem

    problem = check_pdf_readable(blob)
    if problem:
        return None, problem

    return source_format, None
