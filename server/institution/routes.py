"""The school's own settings.

One screen so far, and it exists because of a defect that shipped three times
in a week: exam conditions were a per-case switch, off by default, buried below
the fold of the last step of the case wizard, and named on no other screen in
the product. A professor built three cases believing they were proctored and
none of them was.

**A default, not a policy.** What is stored here seeds the switches on a case
being created and has no authority after that. The case carries its own copy,
the session freezes the case's copy when a student starts, and the student is
governed by the session's. Turning recording off this afternoon cannot reach a
case published this morning or a student working right now -- which is what
makes an appeal answerable.

Why faculty may change it and not only an administrator: the rest of an
institution's settings are governance -- retention, residency -- and belong to
whoever answers for the data. How a case is sat is a teaching decision, and the
person who wants exam conditions is the one running the class. Hence the
narrower ``tenant:exam:manage`` rather than ``tenant:settings:manage``.
"""
from __future__ import annotations

from flask import Blueprint, jsonify, request

from server.audit import audit
from server.auth.guards import faculty_required, requires_permission
from server.auth.permissions import has_permission
from server.auth.session import current_user
from server.lab import integrity
from server.models import Tenant, db
from server.tenancy import current_tenant_id_or_403

institution_bp = Blueprint("institution", __name__, url_prefix="/api/institution")


def _tenant_or_404():
    """The caller's own school, never one named in the request.

    There is no ``tenant_id`` in any body or path here on purpose: a settings
    endpoint that accepted one would be a cross-tenant write waiting to be
    found.
    """
    tenant = Tenant.query.filter_by(id=current_tenant_id_or_403()).first()
    return tenant


def _payload(tenant, user):
    controls = integrity.defaults_for(tenant)
    return {
        "institution": {"id": tenant.id, "name": tenant.name,
                        "retention_months": tenant.retention_months},
        "exam_conditions": {
            "integrity_recording": controls.recording,
            "integrity_auto_submit": controls.auto_submit,
            "integrity_away_limit": controls.away_limit,
        },
        # Said by the server so the screen names the same number the rule uses.
        "max_away_seconds": integrity.MAX_AWAY_SECONDS,
        # Said by the server rather than inferred in the browser, so a read-only
        # viewer gets a read-only screen even if the bundle is wrong about it.
        "can_manage": has_permission(user.role, "tenant:exam:manage"),
    }


@institution_bp.get("/settings")
@faculty_required
@requires_permission("tenant:settings:view")
def get_settings():
    tenant = _tenant_or_404()
    if tenant is None:
        return jsonify(error="not_found"), 404
    return jsonify(**_payload(tenant, current_user()))


@institution_bp.put("/settings/exam-conditions")
@faculty_required
@requires_permission("tenant:exam:manage")
def set_exam_conditions():
    """The three switches, written together.

    They are one chain: auto-submit counts recorded departures, so it cannot
    be on without recording, and the away-time budget submits a session, so it
    cannot be on without auto-submit. ``settings_payload`` applies that before the write
    rather than leaving a combination in the database that every reader has to
    correct.
    """
    tenant = _tenant_or_404()
    if tenant is None:
        return jsonify(error="not_found"), 404

    body = request.get_json(silent=True) or {}
    stored = integrity.settings_payload(body.get("integrity_recording"),
                                        body.get("integrity_auto_submit"),
                                        body.get("integrity_away_limit"))

    # Replaced wholesale rather than mutated in place: SQLAlchemy does not see
    # a mutation inside a JSONB dict, so the write would be silently dropped.
    settings = dict(tenant.settings or {})
    settings[integrity.SETTINGS_KEY] = stored
    tenant.settings = settings

    audit("tenant.settings.exam_conditions", target_type="tenant", target_id=tenant.id,
          meta=stored)
    db.session.commit()
    return jsonify(**_payload(tenant, current_user()))
