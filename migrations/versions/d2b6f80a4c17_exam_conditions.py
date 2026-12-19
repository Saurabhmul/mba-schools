"""Exam conditions: keeping the student on the page, and the record of it.

One new table and nine columns. Additive, like everything after the first
revision.

A professor asked the obvious question: students sit this on their own
laptops, so what stops them opening ChatGPT in another tab? This is the
answer, ported from acharya-ai's online-test integrity feature.

`session_integrity_events` is the evidence, and its shape carries the whole
design. **One row per departure, not per browser event** — alt-tabbing fires
`fullscreenchange` and `visibilitychange` together, and logging both would
tell a teacher a student left twelve times when they left six. The partial
unique index `ux_session_integrity_open_per_session` makes "at most one
departure in flight" a property of the database rather than a promise from a
browser we do not control.

Both timestamps are the server's. The browser reports *that* the student left
and *that* they came back; it never supplies a time or a duration, which are
the only two numbers the teacher reads.

`counted` is the strike, and it is deliberately not the same thing as the
event. A departure shorter than two seconds is a blip and is recorded without
counting, so the teacher's total stays honest while the ladder stays fair.

`client_platform` is on the **event**, not the session, which is where
acharya-ai puts it. A seat there is one sitting at one machine; a lab session
can legitimately span days and devices, and freezing the platform at session
start would let a student who began on a laptop be auto-submitted on their
phone — the exact harm the desktop-only rule exists to prevent.

The two switches exist twice on purpose. On `assignments` they are the
teacher's choice; on `sessions` they are that choice **frozen when the student
started**, for the same reason `guardrail_config_id` is frozen there. A lab's
window can be days long and publishing it can be re-run to move that window,
so reading the assignment at enforcement time would change the rules under a
student already working. Both tables carry the same CHECK: auto-submit cannot
be on without recording, because it counts the events recording produces.

`sessions.submitted_via` says who ended a session — the student, the timeout
sweep, or proctoring. It is a column and not only an audit row because the
teacher's report is built from this table, and "was this taken from them"
belongs on the line they read. NULL on existing rows, and shown as unknown
rather than guessed.

`sessions.position_draft` persists the box the student is typing their
position into. It was never saved, so the timeout sweep, a closed tab, and now
a third strike all threw away half-written work in silence. It is also
evidence: what a student was part-way through saying when their time ran out
is worth a teacher seeing.

Revision ID: d2b6f80a4c17
Revises: c7e41a92b803
Create Date: 2026-11-26

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'd2b6f80a4c17'
down_revision = 'c7e41a92b803'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'session_integrity_events',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('session_id', sa.Integer(), nullable=False),
        sa.Column('tenant_id', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=24), nullable=False),
        sa.Column('started_at', sa.DateTime(), nullable=False),
        sa.Column('ended_at', sa.DateTime(), nullable=True),
        sa.Column('counted', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('client_platform', sa.String(length=16), nullable=True),
        sa.ForeignKeyConstraint(['session_id'], ['sessions.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.CheckConstraint("kind IN ('fullscreen_exit','focus_loss')",
                           name='ck_session_integrity_events_kind'),
        sa.CheckConstraint('ended_at IS NULL OR ended_at >= started_at',
                           name='ck_session_integrity_events_ends_after_start'),
        sa.CheckConstraint("client_platform IS NULL OR client_platform IN ('desktop','mobile')",
                           name='ck_session_integrity_events_platform'),
    )
    op.create_index('ix_session_integrity_events_session', 'session_integrity_events',
                    ['session_id', 'started_at'], unique=False)
    op.create_index('ix_session_integrity_events_tenant', 'session_integrity_events',
                    ['tenant_id'], unique=False)
    # The one that makes "one departure, one row" a database property.
    op.create_index('ux_session_integrity_open_per_session', 'session_integrity_events',
                    ['session_id'], unique=True,
                    postgresql_where=sa.text('ended_at IS NULL'))

    with op.batch_alter_table('assignments', schema=None) as batch_op:
        batch_op.add_column(sa.Column('integrity_recording', sa.Boolean(), nullable=False,
                                      server_default=sa.text('false')))
        batch_op.add_column(sa.Column('integrity_auto_submit', sa.Boolean(), nullable=False,
                                      server_default=sa.text('false')))
        batch_op.create_check_constraint(
            'ck_assignments_auto_submit_needs_recording',
            'integrity_auto_submit = false OR integrity_recording = true',
        )

    with op.batch_alter_table('sessions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('submitted_via', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('integrity_recording', sa.Boolean(), nullable=False,
                                      server_default=sa.text('false')))
        batch_op.add_column(sa.Column('integrity_auto_submit', sa.Boolean(), nullable=False,
                                      server_default=sa.text('false')))
        batch_op.add_column(sa.Column('client_platform', sa.String(length=16), nullable=True))
        batch_op.add_column(sa.Column('position_draft', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('position_draft_at', sa.DateTime(), nullable=True))
        batch_op.create_check_constraint(
            'ck_sessions_submitted_via',
            "submitted_via IS NULL OR submitted_via IN ('student','sweep','proctoring')",
        )
        batch_op.create_check_constraint(
            'ck_sessions_auto_submit_needs_recording',
            'integrity_auto_submit = false OR integrity_recording = true',
        )
        batch_op.create_check_constraint(
            'ck_sessions_client_platform',
            "client_platform IS NULL OR client_platform IN ('desktop','mobile')",
        )

    # Every session that already exists was submitted by the student or by the
    # sweep, and the sweep's are identifiable from the audit log. Leaving them
    # NULL and reading NULL as "unknown" is the honest option: a backfill here
    # would be inventing a fact about sessions that ended before anybody was
    # recording one.


def downgrade():
    with op.batch_alter_table('sessions', schema=None) as batch_op:
        batch_op.drop_constraint('ck_sessions_client_platform', type_='check')
        batch_op.drop_constraint('ck_sessions_auto_submit_needs_recording', type_='check')
        batch_op.drop_constraint('ck_sessions_submitted_via', type_='check')
        batch_op.drop_column('position_draft_at')
        batch_op.drop_column('position_draft')
        batch_op.drop_column('client_platform')
        batch_op.drop_column('integrity_auto_submit')
        batch_op.drop_column('integrity_recording')
        batch_op.drop_column('submitted_via')

    with op.batch_alter_table('assignments', schema=None) as batch_op:
        batch_op.drop_constraint('ck_assignments_auto_submit_needs_recording', type_='check')
        batch_op.drop_column('integrity_auto_submit')
        batch_op.drop_column('integrity_recording')

    op.drop_index('ux_session_integrity_open_per_session', table_name='session_integrity_events')
    op.drop_index('ix_session_integrity_events_tenant', table_name='session_integrity_events')
    op.drop_index('ix_session_integrity_events_session', table_name='session_integrity_events')
    op.drop_table('session_integrity_events')
