"""The faculty dashboard: "Needs your attention".

Ported in shape from acharya-ai's ``pages/dashboard``, whose architecture is
worth keeping exactly:

* **Two rows that say different kinds of thing.** Tiles state what is simply
  true; action cards are things with a person at the other end, each carrying
  the one button that deals with it.
* **A card appears only when it has something to say.** "A card reading zero is
  indistinguishable from a broken one." No cards at all renders "You are all
  caught up".
* **Every figure comes from this one endpoint and nothing on the screen
  recomputes anything.**

This screen is one of the eight the design file does not cover. It is built from
the established tokens and acharya-ai's pattern, and flagged as mine rather than
designed -- see MBA_LAB_PROGRESS.md.
"""
from __future__ import annotations

from datetime import timedelta

from flask import Blueprint, jsonify
from sqlalchemy import func

from server.auth.guards import faculty_required
from server.models import Assignment, Case, Session, User, db, utcnow
from server.tenancy import current_tenant_id_or_403

dashboard_bp = Blueprint("dashboard", __name__, url_prefix="/api/dashboard")


@dashboard_bp.get("/overview")
@faculty_required
def overview():
    tenant_id = current_tenant_id_or_403()
    now = utcnow()

    def count(model, *conditions):
        return db.session.query(func.count(model.id)).filter(
            model.tenant_id == tenant_id, *conditions).scalar() or 0

    live_labs = count(Assignment, Assignment.status == "published",
                      Assignment.opens_at <= now, Assignment.closes_at > now)
    draft_labs = count(Assignment, Assignment.status == "draft")
    awaiting = count(Session, Session.status == "submitted")
    evaluated_unpublished = count(Session, Session.status == "evaluated")
    students = count(User, User.role == "student", User.status == "active")
    due_soon = count(Case, Case.retention_until.isnot(None),
                     Case.retention_until <= now + timedelta(days=30))

    tiles = [
        {"key": "live_labs", "label": "Labs open now", "value": live_labs},
        {"key": "students", "label": "Students on your programme", "value": students},
        {"key": "awaiting", "label": "Sessions awaiting evaluation", "value": awaiting},
    ]

    # Only what has something to say. Each card carries exactly one action.
    cards = []
    if awaiting:
        cards.append({
            "key": "evaluate",
            "headline": f"{awaiting} session{'s' if awaiting != 1 else ''} waiting to be evaluated",
            "detail": "Their windows have closed. Evaluating produces the reading of how each "
                      "student reasoned.",
            "action": {"label": "Go to evaluations", "href": "/evaluations"},
        })
    if evaluated_unpublished:
        cards.append({
            "key": "publish",
            "headline": f"{evaluated_unpublished} report{'s' if evaluated_unpublished != 1 else ''} "
                        "not yet published",
            "detail": "Students see nothing until you publish.",
            "action": {"label": "Review and publish", "href": "/evaluations"},
        })
    if draft_labs:
        cards.append({
            "key": "drafts",
            "headline": f"{draft_labs} lab{'s' if draft_labs != 1 else ''} still a draft",
            "detail": "A draft has no cohort or window yet, so no student can reach it.",
            "action": {"label": "Open my labs", "href": "/labs"},
        })
    if due_soon:
        cards.append({
            "key": "retention",
            "headline": f"{due_soon} case{'s' if due_soon != 1 else ''} due for deletion within 30 days",
            "detail": "Retention is set per lab from your institution's policy. Deletion removes "
                      "the case file and every transcript taken against it.",
            "action": {"label": "Review cases", "href": "/labs"},
        })

    return jsonify(tiles=tiles, cards=cards,
                   all_caught_up=not cards,
                   generated_at=now.isoformat() + "Z")
