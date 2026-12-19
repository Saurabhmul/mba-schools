"""Accepting a case document, and refusing one usefully.

Every refusal here has to name what is wrong and what to do about it. A
professor holding a file that opens fine on their laptop is not helped by
"invalid file".
"""
from __future__ import annotations

import io
import zipfile

from server.cases import upload


def _pdf(pages: int = 1, encrypted: bool = False) -> bytes:
    import fitz
    doc = fitz.open()
    for _ in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), "A case about a decision with no right answer.")
    return doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="x", user_pw="x") \
        if encrypted else doc.tobytes()


def _docx() -> bytes:
    import docx
    document = docx.Document()
    document.add_paragraph("Exhibit 1")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_a_real_pdf_is_accepted():
    fmt, problem = upload.validate(_pdf(), "case.pdf")
    assert fmt == "pdf" and problem is None


def test_a_word_document_is_refused_and_told_which_menu_item_to_use():
    """PDF only, and the refusal has to be actionable: a Word file parses as a
    single page with no images, so page numbers and picture exhibits are both
    lost. "Unsupported file" would leave the teacher nowhere."""
    fmt, problem = upload.validate(_docx(), "case.docx")
    assert fmt is None
    assert problem.code == "word_document"
    assert "Save" in problem.message and "PDF" in problem.message


def test_the_check_reads_the_header_not_the_extension():
    """An extension is a claim the uploader makes; the bytes are what the
    parser will actually meet."""
    fmt, problem = upload.validate(b"I am plain text pretending", "case.pdf")
    assert fmt is None
    assert problem.code == "unsupported_type"
    assert "reads the file itself, not its extension" in problem.message


def test_a_zip_that_is_not_a_word_document_is_refused():
    """A .pptx and an ordinary archive are both zips, and would otherwise sail
    through on the magic bytes alone."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("ppt/presentation.xml", "<xml/>")
    fmt, problem = upload.validate(buffer.getvalue(), "deck.docx")
    assert fmt is None
    assert problem.code == "wrong_office_format"


def test_the_pdf_checks_run_on_everything_that_gets_past_the_type_check():
    """There is one accepted format now, so nothing may reach the store without
    having been opened as a PDF first."""
    fmt, problem = upload.validate(b"%PDF-1.4 but not really", "case.pdf")
    assert fmt is None
    assert problem.code == "unreadable"


def test_a_password_protected_pdf_is_named_as_such():
    """The modules document lists this first among what can go wrong."""
    fmt, problem = upload.validate(_pdf(encrypted=True), "case.pdf")
    assert fmt is None
    assert problem.code == "password_protected"
    assert "save an unprotected copy" in problem.message


def test_a_document_over_the_page_cap_is_refused_with_the_number():
    fmt, problem = upload.validate(_pdf(pages=61), "coursepack.pdf")
    assert fmt is None
    assert problem.code == "too_many_pages"
    assert "61 pages" in problem.message


def test_an_empty_file_is_refused():
    fmt, problem = upload.validate(b"", "case.pdf")
    assert problem.code == "empty"


def test_an_oversized_file_is_refused_before_anything_is_parsed(monkeypatch):
    monkeypatch.setattr(upload.config, "case_max_upload_mb", lambda: 1)
    fmt, problem = upload.validate(b"%PDF-" + b"x" * (2 * 1024 * 1024), "big.pdf")
    assert problem.code == "too_large"
    assert "the limit is 1 MB" in problem.message
