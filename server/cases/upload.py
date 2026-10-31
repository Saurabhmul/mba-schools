"""Accepting a case document.

Module 1. Everything here happens before a single byte is stored, because the
cheapest refusal is the one that never touched the store.

**The type check reads the file header, not the extension.** An extension is a
claim the uploader makes; the first bytes are what the parser will actually
meet.

**A password-protected PDF is detected and named.** The modules document lists
it first among what can go wrong, and "parse failed" is a useless thing to tell
a professor holding a file that opens fine on their laptop.
"""
from __future__ import annotations

from dataclasses import dataclass

from server import config

PDF = "pdf"
DOCX = "docx"

# The first bytes of each. A DOCX is a ZIP, so its magic is PK\x03\x04 -- which
# is why the check below confirms the zip actually contains Word's own parts
# rather than trusting any zip that arrives named .docx.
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
        # archive is also a zip, and would otherwise sail through.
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
            return DOCX, None
        return None, UploadProblem(
            "wrong_office_format",
            "That looks like an Office file, but not a Word document. Upload the case as a PDF "
            "or a Word .docx file.",
        )

    pretty = filename.rsplit(".", 1)[-1].lower() if "." in filename else "file"
    return None, UploadProblem(
        "unsupported_type",
        f"This lab takes a PDF or a Word .docx file. That one is a .{pretty} whatever it is "
        "named — the check reads the file itself, not its extension.",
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

    if source_format == PDF:
        problem = check_pdf_readable(blob)
        if problem:
            return None, problem

    return source_format, None
