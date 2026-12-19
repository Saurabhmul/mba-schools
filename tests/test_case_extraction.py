"""Getting the text out. Mechanical, so it is tested mechanically."""
from __future__ import annotations

import io
import re

from server.cases.extract import (
    ExtractedPage,
    extract_docx,
    looks_interleaved,
    normalise,
    strip_repeated_lines,
)


def test_ligatures_and_smart_quotes_are_normalised():
    """Not cosmetic: a model quoting a figure back quotes what it was given,
    and 'ﬁnancial' does not match 'financial' when the teacher checks."""
    assert normalise("ﬁnancial") == "financial"
    assert normalise("“quoted”") == '"quoted"'
    assert normalise("don’t") == "don't"


def test_a_running_head_on_most_pages_is_stripped():
    """A licensed case repeats its publisher's copyright on every page. Left
    in, it is the most repeated string in the material."""
    pages = [ExtractedPage(number=i, text=f"Harvard Business Publishing\nPage {i} body text")
             for i in range(1, 7)]
    removed = strip_repeated_lines(pages)
    assert "Harvard Business Publishing" in removed
    assert all("Harvard Business Publishing" not in p.text for p in pages)
    assert all("body text" in p.text for p in pages)


def test_a_line_on_only_some_pages_is_kept():
    pages = [ExtractedPage(number=i, text=("Shared\n" if i < 3 else "") + f"Body {i}")
             for i in range(1, 7)]
    strip_repeated_lines(pages)
    assert "Shared" in pages[0].text


def test_too_few_pages_to_judge_strips_nothing():
    """With three pages, 'on more than half' means 'on two', which is not
    evidence of furniture."""
    pages = [ExtractedPage(number=i, text="Repeated\nBody") for i in range(1, 4)]
    assert strip_repeated_lines(pages) == []


def test_an_interleaved_two_column_page_is_detected():
    """The symptom the modules document names: lots of short broken lines."""
    scrambled = "\n".join(["Short fragment here" for _ in range(40)])
    assert looks_interleaved(scrambled)
    prose = "\n".join(
        ["This is an ordinary line of case prose that runs to a normal measure." for _ in range(40)]
    )
    assert not looks_interleaved(prose)


def test_a_short_page_is_not_judged_interleaved():
    assert not looks_interleaved("one\ntwo\nthree")


def _docx_with_table() -> bytes:
    import docx
    document = docx.Document()
    document.add_paragraph("Exhibit 2: Driver Total Cost of Ownership")
    table = document.add_table(rows=2, cols=3)
    for col, value in enumerate(["Line item", "Petrol", "Electric"]):
        table.cell(0, col).text = value
    for col, value in enumerate(["Energy per 100 km", "$9.50", "$3.20 home / $6.80 public"]):
        table.cell(1, col).text = value
    document.add_paragraph("Text that comes after the exhibit.")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_a_docx_table_becomes_markdown_in_body_order():
    """**In body order specifically.** python-docx exposes paragraphs and
    tables as separate collections, and reading them in turn would put every
    exhibit at the end, detached from the text that introduces it."""
    text = extract_docx(_docx_with_table()).text
    assert "| Line item | Petrol | Electric |" in text
    assert "| --- | --- | --- |" in text
    # The relationship between the cells is the content: in the Uber case the
    # charging-access row of Exhibit 2 is the whole argument.
    assert "$3.20 home / $6.80 public" in text
    # Body order: the caption before the table, the following text after it.
    assert text.index("Exhibit 2:") < text.index("| Line item") < text.index("comes after")


def test_a_docx_is_one_page_and_says_why():
    """A Word file has no pages until it is laid out, and inventing page breaks
    would make "page 7" mean nothing on the review screen."""
    extraction = extract_docx(_docx_with_table())
    assert extraction.page_count == 1
    assert any("no fixed pages" in n for n in extraction.notes)


def test_the_structure_prompt_asks_for_nothing_we_throw_away():
    """Every key the model is asked for costs output tokens, and output tokens
    are the wall clock of the longest step in the parse.

    `sections: [{heading, text, page}]` used to sit in this prompt under the
    "copy text verbatim" rule, so the model wrote the entire case back out --
    and nothing read it. On the 17-page Uber case that was 100.7s against 39.1s
    without, for output that went straight in the bin. The guard is here rather
    than in a comment because the cost is invisible at the call site: the key
    reads as free, and only a stopwatch shows otherwise.
    """
    from server.cases.structure import STRUCTURE_PROMPT

    # What ingest and the review screen actually consume.
    consumed = {"title", "subtitle", "summary", "topics",
                "exhibits", "questions", "questions_found", "notes"}
    # The JSON shape sits between the first "{" after "this shape:" and its
    # closing brace; the keys asked for are the quoted names at its top level.
    shape = STRUCTURE_PROMPT.split("this shape:", 1)[1]
    shape = shape[shape.index("{"):shape.index("\n}") + 2]
    asked = set(re.findall(r'^\s{2}"(\w+)"\s*:', shape, re.M))

    assert asked, "the prompt's JSON shape moved; this guard needs updating"
    assert asked <= consumed, f"the prompt asks for keys nothing reads: {asked - consumed}"
