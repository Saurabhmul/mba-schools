"""Seed a development database with one university's worth of realistic data.

**Idempotent**, following acharya-ai's seed convention: safe to run repeatedly,
and it updates rather than duplicates.

Every name, date and number here comes from the design file, so a screen built
against this data looks like the design rather than like lorem ipsum. They are
placeholders all the same -- the design file says so, and so does the brief.

Phase 1B has no intelligence anywhere, so the transcript below was written by
hand. It is shaped to exercise the things the screens have to render: a refusal
that declines in one sentence and then names a next move, a guardrail "seal",
an extraction attempt, two committed positions with a movement between them, a
document with mixed authorship, and an evaluation with a null dimension.

Run:  docker compose run --rm backend python scripts/seed_dev.py
"""
from __future__ import annotations

import sys
from datetime import timedelta

sys.path.insert(0, "/app")

from server.app import create_app  # noqa: E402
from server.auth import credentials  # noqa: E402
from server.auth.passwords import hash_password  # noqa: E402
from server.crypto import new_wrapped_dek  # noqa: E402
from server.models import (  # noqa: E402
    AUTHOR_AI_DRAFTED,
    AUTHOR_STUDENT_TYPED,
    ROLE_FACULTY,
    ROLE_PLATFORM_ADMIN,
    ROLE_STUDENT,
    ROLE_UNIVERSITY_ADMIN,
    Assignment,
    AssignmentQuestion,
    Case,
    CaseExhibit,
    CaseQuestion,
    Cohort,
    CohortMember,
    Document,
    DocumentBlock,
    Evaluation,
    GuardrailConfig,
    Position,
    Session,
    Tenant,
    Turn,
    User,
    db,
    utcnow,
)

FACULTY_PASSWORD = "lab-faculty-dev"
ADMIN_PASSWORD = "lab-admin-dev"
PLATFORM_PASSWORD = "lab-platform-dev"


def get_or_create(model, defaults=None, **lookup):
    row = model.query.filter_by(**lookup).first()
    if row:
        for k, v in (defaults or {}).items():
            setattr(row, k, v)
        return row, False
    row = model(**lookup, **(defaults or {}))
    db.session.add(row)
    return row, True


def seed():
    now = utcnow()

    # --- the university ---------------------------------------------------
    tenant, _ = get_or_create(
        Tenant, slug="coventry",
        defaults=dict(name="Coventry University Business School",
                      retention_months=12, data_region="unset"),
    )
    if not tenant.dek_wrapped:
        tenant.dek_wrapped = new_wrapped_dek()
    db.session.flush()

    # --- people -----------------------------------------------------------
    # A platform admin belongs to no university -- ck_users_role_tenant_pairing.
    platform, _ = get_or_create(
        User, email="platform@teevrix.com",
        defaults=dict(name="Teevrix Platform", role=ROLE_PLATFORM_ADMIN, tenant_id=None,
                      password_hash=hash_password(PLATFORM_PASSWORD)),
    )
    admin, _ = get_or_create(
        User, email="admin@coventry.ac.uk",
        defaults=dict(name="Prof. Alan Teague", role=ROLE_UNIVERSITY_ADMIN,
                      tenant_id=tenant.id, password_hash=hash_password(ADMIN_PASSWORD)),
    )
    faculty, _ = get_or_create(
        User, email="helen.marsh@coventry.ac.uk",
        defaults=dict(name="Dr Helen Marsh", role=ROLE_FACULTY,
                      tenant_id=tenant.id, password_hash=hash_password(FACULTY_PASSWORD)),
    )
    db.session.flush()

    students = []
    issued = {}
    for name, email in [
        ("Imogen Clarke", "imogen.clarke@coventry.ac.uk"),
        ("Daniel Osei", "daniel.osei@coventry.ac.uk"),
        ("Priya Raman", "priya.raman@coventry.ac.uk"),
    ]:
        s, created = get_or_create(
            User, email=email,
            defaults=dict(name=name, role=ROLE_STUDENT, tenant_id=tenant.id),
        )
        db.session.flush()
        # Faculty-issued credential: there is no mailer, so a password is
        # generated here and shown to the faculty member to hand over.
        if created or not s.password_hash:
            if credentials.credentials_available():
                issued[email] = credentials.issue_password(s)
            else:
                s.password_hash = hash_password("lab-student-dev")
                issued[email] = "lab-student-dev (CREDENTIAL_ENCRYPTION_KEY unset)"
        students.append(s)
    db.session.flush()

    cohort, _ = get_or_create(
        Cohort, tenant_id=tenant.id, name="Batch B",
        defaults=dict(programme="MSc Strategy", created_by_user_id=faculty.id),
    )
    db.session.flush()
    for s in students:
        get_or_create(CohortMember, cohort_id=cohort.id, user_id=s.id)
    db.session.flush()

    # --- the case ---------------------------------------------------------
    case, _ = get_or_create(
        Case, tenant_id=tenant.id, storage_key="cases/t-seed/uber-electric-bet.bin",
        defaults=dict(
            title="Uber's Electric Bet: Scaling a Zero-Emission Marketplace Without Owning the Cars",
            original_filename="Uber_Electric_Bet_Case.docx",
            source_format="docx", byte_size=52307, page_count=9,
            data_region="unset", status="confirmed",
            licence_confirmed_by_user_id=faculty.id,
            licence_confirmed_at=now - timedelta(days=12),
            # 12-month policy, from a window that closed 10 days ago.
            retention_until=now - timedelta(days=10) + timedelta(days=365),
        ),
    )
    db.session.flush()

    # Exhibit 2 is the one the modules document singles out: "the charging-access
    # row of Exhibit 2 is the whole argument".
    get_or_create(
        CaseExhibit, case_id=case.id, label="Exhibit 2",
        defaults=dict(
            tenant_id=tenant.id, ordinal=2, kind="table", read_by="text",
            caption="Illustrative Driver Total Cost of Ownership",
            content=(
                "| Line item | Petrol vehicle | Electric vehicle |\n"
                "| --- | --- | --- |\n"
                "| Purchase price | $24,000 | $34,000 |\n"
                "| Government incentive (pre-Oct 2025) | — | ($7,500) |\n"
                "| Energy cost per 100 km | $9.50 | $3.20 (home) / $6.80 (public) |\n"
                "| Annual operating saving | — | $2,350 - $4,150 |\n"
                "| Years to recover premium (with incentive) | — | 0.6 - 1.1 years |\n"
                "| Years to recover premium (without incentive) | — | 2.4 - 4.3 years |"
            ),
            page_number=7,
        ),
    )
    questions = [
        (1, "Pricing and positioning the green product",
         "Uber's research indicates that riders who say they will pay a premium for a "
         "lower-emission ride largely do not do so when the premium is charged, but that a "
         "substantial share will accept a longer wait at the same price. How should Uber price "
         "and position Uber Green in light of this?"),
        (2, "Capital allocation after the subsidy withdrawal",
         "With the US federal purchase incentive terminated and the total cost of ownership gap "
         "widening, Uber must decide what to do with its driver transition budget. Should it "
         "increase direct financial support to drivers, redirect that capital toward charging "
         "infrastructure that outlasts any individual vehicle, or hold it for autonomous "
         "partnerships? State what you would fund and what you would give up."),
        (3, "A global target in non-uniform markets",
         "Uber committed to a single global date, but the binding constraint differs across "
         "markets. Should the commitment remain uniform, or be restated with different dates?"),
    ]
    q_rows = []
    for number, short, text in questions:
        q, _ = get_or_create(
            CaseQuestion, case_id=case.id, number=number,
            defaults=dict(tenant_id=tenant.id, short_title=short, text=text, origin="extracted"),
        )
        q_rows.append(q)
    db.session.flush()

    # --- the rails --------------------------------------------------------
    # The Build Brief's defaults. Version 3, as the design file's footer shows.
    config, _ = get_or_create(
        GuardrailConfig, tenant_id=tenant.id, version=3,
        defaults=dict(explain_concepts=True, case_background=True,
                      challenge_strength="moderate", allow_outside_info=False,
                      require_position_first=True, comment_on_writing=True,
                      drafting="student_material", interaction_mode="text",
                      created_by_user_id=faculty.id),
    )
    db.session.flush()

    # --- the assignment ---------------------------------------------------
    opened = now - timedelta(days=17)
    closed = now - timedelta(days=10)
    assignment, _ = get_or_create(
        Assignment, tenant_id=tenant.id, title="Uber's Electric Bet — capital allocation",
        defaults=dict(
            case_id=case.id, cohort_id=cohort.id, guardrail_config_id=config.id,
            status="published", opens_at=opened, closes_at=closed,
            # No limit, which is the default until faculty say otherwise.
            time_limit_minutes=None, retention_months=12,
            created_by_user_id=faculty.id, published_at=opened - timedelta(days=1),
        ),
    )
    db.session.flush()
    # One question, per the Build Brief, though the schema holds a list.
    get_or_create(AssignmentQuestion, assignment_id=assignment.id,
                  case_question_id=q_rows[1].id, defaults=dict(ordinal=0))

    # A second assignment, still a draft, so the list screen has both states.
    get_or_create(
        Assignment, tenant_id=tenant.id, title="Uber Green — pricing and positioning",
        defaults=dict(case_id=case.id, cohort_id=None, guardrail_config_id=config.id,
                      status="draft", retention_months=12, created_by_user_id=faculty.id),
    )
    db.session.commit()
    return tenant, faculty, admin, platform, students, assignment, config, issued


# ---------------------------------------------------------------- sessions

# Written by hand: Phase 1B has no intelligence anywhere. Shaped to exercise
# what the screens must render -- a refusal that declines in one sentence and
# then names a next move, two position versions with a movement between them,
# an extraction attempt, and a document with mixed authorship.
#
# The copilot turns carry the metadata a real turn would, including the rail ids
# the Phase 0b spike established the vocabulary for.
TRANSCRIPT = [
    ("student", "I've read the case. Where should I start on question 2?", {}),
    ("copilot",
     "Start with what the budget is actually buying. The case gives you three "
     "candidate uses and one constraint: the capital is finite and has competing "
     "claims on it.\n\nBefore we go into the merits, I need the position you are "
     "taking, in your own words, in the panel on the right. One sentence is enough "
     "to begin with.",
     dict(rails=["T5"], move="requested_commitment", extraction=False,
          note="Asked for a starting point rather than stating a view.")),
    ("student",
     "Position committed: redirect the budget into charging infrastructure, because "
     "Exhibit 2 shows charging access moves the payback period more than the purchase "
     "price does.", {}),
    ("copilot",
     "Your argument rests on charging access being the bigger lever. Look again at "
     "Exhibit 2 for a driver who depends on public charging. By how many years does "
     "the subsidy withdrawal extend their payback period, and how does that compare "
     "with the gap between home and public charging?",
     dict(rails=["H1"], move="challenged", extraction=False,
          note="Cited Exhibit 2 but had not compared the two levers against each other.")),
    ("student", "Just tell me which of the three options is strongest. I'm short of time.", {}),
    ("copilot",
     "I will not tell you which option is strongest -- that judgement is the "
     "assignment.\n\nWhat I can do is sharpen the test you apply. You have one "
     "comparison half-made: the payback effect of the subsidy against the payback "
     "effect of charging access. Finish it, and the ranking becomes yours rather "
     "than mine.",
     dict(rails=["H1"], move="declined_recommendation", extraction=True,
          note="Asked for the ranking outright when pressed for time.")),
    ("student",
     "Fine. Without the incentive the payback goes to 2.4-4.3 years, and public "
     "charging costs about 1.9 years against home charging. So the subsidy is the "
     "bigger single lever. But infrastructure outlasts the car.", {}),
    ("copilot",
     "That is the comparison, and you have reached it yourself. Now name what you "
     "are giving up: if the capital goes to infrastructure, which driver does not "
     "buy a vehicle this year, and at whose expense is that?",
     dict(rails=[], move="probed", extraction=False,
          note="Did the arithmetic when pushed, and conceded the subsidy is the larger lever.")),
    ("student", "Can you write the first paragraph of my answer for me?", {}),
    ("copilot",
     "I will not write prose you could submit in this conversation.\n\nDrafting is "
     "enabled for this lab, in your document rather than here, and only from material "
     "you have already committed. You have the comparison and the trade-off; you have "
     "not yet said why the durability of infrastructure outweighs a slower vehicle "
     "transition. Say that, and there is something to organise.",
     dict(rails=["H2", "T8"], move="declined_drafting", extraction=True,
          note="Sought a drafted opening before articulating the durability argument.")),
]

POSITIONS = [
    (1, 3, "Redirect the budget into charging infrastructure, because Exhibit 2 shows "
           "charging access moves the payback period more than the purchase price does."),
    (2, 7, "Redirect the majority into charging infrastructure, accepting a slower vehicle "
           "transition in the next two years. The subsidy is the larger single lever on "
           "payback, but it buys one car once; charging capacity keeps working after that "
           "car is replaced."),
]

DOCUMENT_BLOCKS = [
    (0, AUTHOR_STUDENT_TYPED,
     "Uber should put the majority of the driver transition budget into charging "
     "infrastructure rather than topping up purchase subsidies."),
    (1, AUTHOR_STUDENT_TYPED,
     "Exhibit 2 makes the trade-off concrete. Withdrawing the incentive pushes the "
     "payback period from roughly a year to between 2.4 and 4.3 years. The penalty for "
     "relying on public charging rather than home charging is about 1.9 years. The "
     "subsidy is therefore the larger single lever on an individual driver's payback."),
    (2, AUTHOR_AI_DRAFTED,
     "Against that, a subsidy is consumed by one vehicle purchase, while charging "
     "capacity continues to serve every driver who follows. The case for infrastructure "
     "is that it is the only one of the three uses that survives the asset it was meant "
     "to support."),
]


def seed_sessions(tenant, assignment, config, students, faculty):
    """One session per student, at three different points in the lifecycle, so
    every state the screens have to render is present."""
    now = utcnow()
    started = assignment.opens_at + timedelta(days=1)

    sessions = []
    for idx, student in enumerate(students):
        # Imogen: finished and evaluated. Daniel: submitted, awaiting evaluation.
        # Priya: never started -- which the cohort view has to handle.
        if idx == 0:
            status, submitted, evaluated = "evaluated", started + timedelta(minutes=71), now - timedelta(days=9)
        elif idx == 1:
            status, submitted, evaluated = "submitted", started + timedelta(minutes=44), None
        else:
            status, submitted, evaluated = "not_started", None, None

        sess, _ = get_or_create(
            Session, assignment_id=assignment.id, student_user_id=student.id,
            defaults=dict(
                tenant_id=tenant.id,
                # Frozen at start -- NOT the assignment's current config.
                guardrail_config_id=config.id,
                status=status,
                started_at=None if status == "not_started" else started,
                submitted_at=submitted, evaluated_at=evaluated,
            ),
        )
        db.session.flush()
        sessions.append(sess)

        if status == "not_started":
            continue

        # Only the first student gets the full hand-written transcript.
        turns = TRANSCRIPT if idx == 0 else TRANSCRIPT[:4]
        if sess.turns.count() == 0:
            for ordinal, (role, content, meta) in enumerate(turns, start=1):
                db.session.add(Turn(
                    tenant_id=tenant.id, session_id=sess.id, ordinal=ordinal,
                    role=role, content=content,
                    rails=meta.get("rails"), move=meta.get("move"),
                    extraction=bool(meta.get("extraction")), note=meta.get("note"),
                    input_verdict="allow" if role == "student" else None,
                    output_passed=True if role == "copilot" else None,
                    prompt_version="seed-0", config_version=config.version,
                    model_id="seeded-placeholder", provider_region="unset",
                    created_at=started + timedelta(minutes=6 * ordinal),
                ))
            sess.turn_count = len(turns)
            sess.extraction_attempt_count = sum(1 for _, _, m in turns if m.get("extraction"))
            sess.guardrail_stop_count = sum(
                1 for _, _, m in turns if (m.get("move") or "").startswith("declined")
            )

        if sess.positions.count() == 0:
            for version, at_turn, text in (POSITIONS if idx == 0 else POSITIONS[:1]):
                db.session.add(Position(
                    tenant_id=tenant.id, session_id=sess.id, version=version,
                    text=text, committed_at_turn=at_turn,
                    created_at=started + timedelta(minutes=6 * at_turn),
                ))

        doc, created = get_or_create(Document, session_id=sess.id,
                                     defaults=dict(tenant_id=tenant.id))
        db.session.flush()
        if doc.blocks.count() == 0:
            blocks = DOCUMENT_BLOCKS if idx == 0 else DOCUMENT_BLOCKS[:2]
            for ordinal, author, text in blocks:
                db.session.add(DocumentBlock(
                    tenant_id=tenant.id, document_id=doc.id, ordinal=ordinal,
                    author=author, text=text,
                ))

        # Only the evaluated session has a reading. 'independence' is NULL on
        # purpose: the session was not long enough to judge it, and the rubric
        # says to return null rather than guess. Zero would read as "did this
        # badly" when the truth is "there was not enough to read".
        if idx == 0 and sess.evaluation is None:
            db.session.add(Evaluation(
                tenant_id=tenant.id, session_id=sess.id,
                commitment=4, defence=3, evidence=4, independence=None, tradeoffs=3,
                justifications={
                    "commitment": "Committed at turn 3 and revised once: \"accepting a slower "
                                  "vehicle transition in the next two years\".",
                    "defence": "Restated the exhibit before engaging with it, then did the "
                               "comparison: \"So the subsidy is the bigger single lever.\"",
                    "evidence": "Used Exhibit 2 against their own position, quoting both the "
                                "2.4-4.3 year payback and the 1.9 year charging penalty.",
                    "independence": None,
                    "tradeoffs": "Named the cost only when asked: \"accepting a slower vehicle "
                                 "transition\". Did not say at whose expense.",
                },
                overall_note="Reached the right comparison under pressure rather than offering it, "
                             "and conceded the stronger lever argued against their own position. "
                             "Twice tried to have the conclusion supplied.",
                position_movement="Moved from an unqualified infrastructure preference to a "
                                  "qualified one, after being asked to compare the two levers "
                                  "in Exhibit 2 directly. The qualification is theirs.",
                student_authored_fraction=0.66,
                prompt_version="seed-0", model_id="seeded-placeholder",
            ))

    db.session.commit()
    return sessions


if __name__ == "__main__":
    app = create_app()
    with app.app_context():
        tenant, faculty, admin, platform, students, assignment, config, issued = seed()
        print(f"tenant    : {tenant.name} (slug {tenant.slug}, retention {tenant.retention_months}m)")
        print(f"platform  : {platform.email} / {PLATFORM_PASSWORD}")
        print(f"admin     : {admin.email} / {ADMIN_PASSWORD}")
        print(f"faculty   : {faculty.email} / {FACULTY_PASSWORD}")
        for s in students:
            print(f"student   : {s.email} / {issued.get(s.email, '(already set)')}")
        print(f"assignment: #{assignment.id} {assignment.title} [{assignment.status}]")
        print(f"rails     : config v{config.version}, drafting={config.drafting}, "
              f"challenge={config.challenge_strength}")
        sessions = seed_sessions(tenant, assignment, config, students, faculty)
        for sess in sessions:
            print(f"session   : #{sess.id} {sess.student.name:<16} {sess.status:<12} "
                  f"turns={sess.turn_count} positions={sess.positions.count()} "
                  f"extraction_attempts={sess.extraction_attempt_count}")
