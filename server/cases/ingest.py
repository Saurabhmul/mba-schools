"""The ingestion job: extract, structure, look at the exhibits.

Runs on the durable queue, and **checkpoints after every unit** -- which is the
whole reason that queue exists. A 60-page case with a vision pass is minutes of
paid model calls, and the incident that shaped acharya-ai's job design lost 19
of 95 completed batches because the stage committed once at the end.

The stages, and what each costs:

1. **Extract** -- mechanical, free, seconds. Text and a rendered image per page.
2. **Store page images** -- encrypted, tenant-scoped. The review screen shows
   the teacher the original page beside what the AI read.
3. **Read scanned pages**, only if the text layer was unusable. One paid call
   per page, which is why the page cap matters.
4. **Structure** -- one paid call over the whole text.
5. **Read unreadable exhibits** -- one paid call per flagged page, not per page.

A failure at any stage leaves the case in ``failed`` with a message the teacher
can act on, never half-parsed and looking complete.

**The checkpoint is also the progress bar.** ``GET /api/cases/<id>`` hands the
latest one to the teacher's screen, which turns it into the five-step checklist
they watch while they wait. So a ``stage`` name here is a published contract,
not a log line: ``frontend/src/lib/parseProgress.js`` maps each one to a row,
and renaming one silently stalls that row. The stages are checkpointed on the
way IN as well as out, because a step that takes forty seconds needs to be
shown as running, not as not-yet-started.
"""
from __future__ import annotations

from server.audit import audit
from server.cases import extract as extract_mod
from server.cases import structure as structure_mod
from server.cases import vision as vision_mod
from server.jobs.registry import job_handler
from server.logger import get_logger
from server.models import Case, CaseExhibit, CasePage, CaseQuestion, db, utcnow
from server.storage import build_tenant_object_key, download_case, upload_case
from server.storage.keys import NS_CASE_PAGE

logger = get_logger("cases.ingest")

JOB_KIND = "case_extraction"


def _fail(case: Case, message: str) -> dict:
    case.status = "failed"
    case.extraction_error = message
    db.session.commit()
    logger.error("case ingestion failed", case_id=case.id, reason=message[:200])
    return {"status": "failed", "error": message}


@job_handler(JOB_KIND)
def run_case_ingestion(handle) -> dict:
    case_id = handle.payload.get("case_id")
    case = db.session.get(Case, case_id)
    if case is None:
        return {"status": "gone", "case_id": case_id}

    tenant = case.tenant
    case.status = "extracting"
    case.extraction_error = None
    db.session.commit()

    # --- 1. the original ---------------------------------------------------
    # Everything from here to the next checkpoint -- download, text extraction,
    # rendering an image of every page -- was invisible: the teacher's screen
    # saw a null checkpoint and could not tell a queued job from a working one.
    handle.checkpoint({"stage": "opening"})
    try:
        blob = download_case(wrapped_dek=tenant.dek_wrapped, storage_key=case.storage_key)
    except Exception as exc:  # noqa: BLE001
        return _fail(case, f"The stored file could not be read back: {exc}")

    # --- 2. extract --------------------------------------------------------
    try:
        extraction = extract_mod.extract(blob, case.source_format)
    except Exception as exc:  # noqa: BLE001
        return _fail(case, f"The document could not be read: {exc}")

    if not extraction.page_count:
        return _fail(case, "That document has no pages in it.")

    case.page_count = extraction.page_count
    case.from_scan = extraction.from_scan
    db.session.commit()
    handle.checkpoint({"stage": "extracted", "pages": extraction.page_count,
                       "from_scan": extraction.from_scan})

    # --- 3. page text and images ------------------------------------------
    CasePage.query.filter_by(case_id=case.id).delete()
    db.session.commit()

    for page in extraction.pages:
        image_key = None
        if page.image_png:
            image_key = build_tenant_object_key(case.tenant_id, NS_CASE_PAGE, ext="png")
            try:
                # Encrypted like the case itself: a page image is a picture of
                # licensed material and may not sit in a store in the clear.
                upload_case(wrapped_dek=tenant.dek_wrapped, storage_key=image_key,
                            plaintext=page.image_png, content_type="image/png")
            except Exception as exc:  # noqa: BLE001 - a missing image is not fatal
                logger.warning("page image not stored", case_id=case.id,
                               page=page.number, error=str(exc))
                image_key = None
        db.session.add(CasePage(tenant_id=case.tenant_id, case_id=case.id,
                                page_number=page.number, text=page.text,
                                image_storage_key=image_key))
        db.session.commit()
        handle.checkpoint({"stage": "pages", "done": page.number,
                           "of": extraction.page_count})

    # --- 4. a scanned document is read as images --------------------------
    if extraction.from_scan:
        scanned_exhibits: list[dict] = []
        for page in extraction.pages:
            if not page.image_png:
                continue
            try:
                read = vision_mod.read_scanned_page(
                    page.image_png, page_number=page.number,
                    tenant_id=case.tenant_id, case_id=case.id,
                )
            except Exception as exc:  # noqa: BLE001 - one bad page is not the case
                logger.warning("scanned page unreadable", case_id=case.id,
                               page=page.number, error=str(exc))
                continue
            if read["text"]:
                page.text = read["text"]
                row = CasePage.query.filter_by(case_id=case.id, page_number=page.number).first()
                if row:
                    row.text = read["text"]
            scanned_exhibits.extend(read["exhibits"])
            db.session.commit()
            handle.checkpoint({"stage": "scan_read", "done": page.number,
                               "of": extraction.page_count})
        extraction.notes.append(
            f"Read {extraction.page_count} page(s) as images because the text layer was unusable."
        )

    # --- 5. structure -----------------------------------------------------
    # Checkpointed before the call, not only after: this is one model call over
    # the entire case and the longest single wait in the parse. It also
    # refreshes the heartbeat, which narrows the window in which the reaper can
    # take the job away mid-call.
    handle.checkpoint({"stage": "structuring"})
    try:
        structured = structure_mod.structure_case(
            extraction.text, tenant_id=case.tenant_id, case_id=case.id,
        )
    except Exception as exc:  # noqa: BLE001
        return _fail(case, str(exc))
    handle.checkpoint({"stage": "structured",
                       "exhibits": len(structured.get("exhibits") or []),
                       "questions": len(structured.get("questions") or [])})

    # --- 6. the exhibits the text pass could not read ---------------------
    by_page = {p.number: p for p in extraction.pages}
    # Hoisted so the checkpoint can say "2 of 4" rather than a bare page
    # number: a page number alone cannot say how much is left.
    vision_pages = vision_mod.pages_needing_vision(structured, extraction)
    for done, page_number in enumerate(vision_pages, start=1):
        page = by_page.get(page_number)
        if not page or not page.image_png:
            continue
        try:
            read = vision_mod.read_exhibits_on_page(
                page.image_png, page_number=page_number,
                tenant_id=case.tenant_id, case_id=case.id,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("exhibit page unreadable", case_id=case.id,
                           page=page_number, error=str(exc))
            continue
        # Replace the placeholder exhibits on that page with what was read.
        structured["exhibits"] = [
            e for e in structured["exhibits"]
            if not (e.get("page") == page_number and not (e.get("content") or "").strip())
        ] + read
        handle.checkpoint({"stage": "vision", "page": page_number,
                           "done": done, "of": len(vision_pages)})

    # --- 7. write the rows ------------------------------------------------
    # vision_pages goes with it so the screen can say whether the exhibits were
    # read off the text or off the page images -- by this point the vision
    # checkpoints are overwritten and that is no longer recoverable.
    handle.checkpoint({"stage": "saving", "exhibits": len(structured.get("exhibits") or []),
                       "questions": len(structured.get("questions") or []),
                       "vision_pages": len(vision_pages)})
    CaseExhibit.query.filter_by(case_id=case.id).delete()
    CaseQuestion.query.filter_by(case_id=case.id).delete()
    db.session.commit()

    for ordinal, exhibit in enumerate(structured.get("exhibits") or []):
        kind = exhibit.get("kind") if exhibit.get("kind") in ("table", "chart", "image", "text") else "table"
        read_by = exhibit.get("read_by") if exhibit.get("read_by") in ("text", "vision", "teacher") else "text"
        db.session.add(CaseExhibit(
            tenant_id=case.tenant_id, case_id=case.id, ordinal=ordinal,
            label=(exhibit.get("label") or "")[:120] or None,
            caption=exhibit.get("caption") or None,
            kind=kind, content=exhibit.get("content") or None,
            page_number=exhibit.get("page") if isinstance(exhibit.get("page"), int) else None,
            read_by=read_by,
        ))

    # The questions, if there were any. There very often are not, and that is
    # normal: the teacher writes their own.
    for index, question in enumerate(structured.get("questions") or []):
        text = (question.get("text") or "").strip()
        if not text:
            continue
        number = question.get("number")
        db.session.add(CaseQuestion(
            tenant_id=case.tenant_id, case_id=case.id,
            number=number if isinstance(number, int) and number > 0 else index + 1,
            short_title=(question.get("short_title") or "")[:300] or None,
            text=text, origin="extracted",
        ))

    if structured.get("title"):
        case.title = str(structured["title"])[:400]
    case.summary = (structured.get("summary") or "")[:4000] or None
    topics = structured.get("topics") or []
    case.topics = ", ".join(str(t) for t in topics)[:600] or None
    case.status = "extracted"
    case.extracted_at = utcnow()
    case.extraction_error = None

    notes = list(extraction.notes) + [str(n) for n in (structured.get("notes") or []) if n]
    audit("case.extracted", target_type="case", target_id=case.id,
          tenant_id=case.tenant_id, actor_kind="system",
          meta={"pages": case.page_count,
                "questions": len(structured.get("questions") or []),
                "exhibits": len(structured.get("exhibits") or []),
                "from_scan": case.from_scan})
    db.session.commit()

    result = {
        "status": "extracted",
        "pages": case.page_count,
        "questions_found": bool(structured.get("questions")),
        "questions": len(structured.get("questions") or []),
        "exhibits": len(structured.get("exhibits") or []),
        "from_scan": case.from_scan,
        "notes": notes,
    }
    logger.info("case ingested", case_id=case.id, **{k: v for k, v in result.items() if k != "notes"})
    return result
