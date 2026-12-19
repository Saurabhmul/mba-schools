"""What each role may do.

Ported from acharya-ai's ``server/permissions.py``, including its rule:

    **Never reference an ad-hoc permission string at a call site.** Add it here
    first. A typo'd string at a call site silently grants nothing, or silently
    grants everything, depending on which side of the check it is on.

Four roles. Note what ``student`` does *not* hold: a student may read their own
assignments and work their own session, and nothing else. Every faculty route
refuses them twice -- by permission, and by ``faculty_required``.
"""
from __future__ import annotations

from server.models import (
    ROLE_FACULTY,
    ROLE_PLATFORM_ADMIN,
    ROLE_STUDENT,
    ROLE_UNIVERSITY_ADMIN,
)

PERMISSIONS = frozenset({
    # Cases and labs
    "case:view", "case:upload", "case:edit", "case:delete",
    "assignment:view", "assignment:manage", "assignment:publish",
    "guardrail:view", "guardrail:manage",
    # People
    "cohort:view", "cohort:manage",
    "student:view", "student:manage", "student:credentials",
    "staff:view", "staff:manage",
    # Results
    "evaluation:view", "evaluation:manage", "evaluation:override", "evaluation:publish",
    "report:view", "report:export",
    # The student's own work
    "session:own",
    # Institution
    "tenant:settings:view", "tenant:settings:manage",
    # Exam conditions are carved out of ``tenant:settings:manage`` on
    # purpose. The rest of the institution's settings are governance --
    # retention, residency -- and belong to an administrator. How a case is
    # sat is a teaching decision, and the professor who wants it is the one
    # holding the class.
    "tenant:exam:manage",
    # Platform
    "platform:tenants", "platform:audit",
})

_FACULTY = frozenset({
    "case:view", "case:upload", "case:edit",
    "assignment:view", "assignment:manage", "assignment:publish",
    "guardrail:view", "guardrail:manage",
    "cohort:view", "cohort:manage",
    "student:view", "student:manage", "student:credentials",
    "evaluation:view", "evaluation:manage", "evaluation:override", "evaluation:publish",
    "report:view", "report:export",
    "tenant:settings:view", "tenant:exam:manage",
})

# Everything a faculty member can do, plus managing staff and the institution's
# own settings -- including the retention policy, which is a governance
# decision rather than a teaching one.
_UNIVERSITY_ADMIN = _FACULTY | frozenset({
    "staff:view", "staff:manage",
    "tenant:settings:manage",
    "case:delete",
})

# A student holds exactly one thing: their own session.
_STUDENT = frozenset({"session:own"})

ROLE_PERMISSIONS = {
    ROLE_PLATFORM_ADMIN: PERMISSIONS,
    ROLE_UNIVERSITY_ADMIN: _UNIVERSITY_ADMIN,
    ROLE_FACULTY: _FACULTY,
    ROLE_STUDENT: _STUDENT,
}

# Every permission named above must exist. A typo in one of these sets would
# otherwise grant a permission no check ever asks about.
for _role, _perms in ROLE_PERMISSIONS.items():
    _unknown = _perms - PERMISSIONS
    if _unknown:
        raise RuntimeError(f"role {_role} references unknown permissions: {sorted(_unknown)}")


def permissions_for(role: str | None) -> frozenset[str]:
    return ROLE_PERMISSIONS.get(role or "", frozenset())


def has_permission(role: str | None, permission: str) -> bool:
    if permission not in PERMISSIONS:
        raise RuntimeError(f"unknown permission {permission!r} -- add it to PERMISSIONS first")
    return permission in permissions_for(role)
