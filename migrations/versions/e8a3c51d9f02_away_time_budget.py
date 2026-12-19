"""The away-time budget: a third switch, frozen the same way as the other two.

Two columns and two CHECKs. Additive.

Strikes count how often a student left the lab and never how long. Leaving
once for fifteen minutes cost one strike and left two in hand, while the server
heard nothing the whole time the student was away. `integrity_away_limit` turns
on a total budget — counted time away, added up across the session — and when
it is spent the session is submitted exactly as a third strike submits it. The
budget itself is `integrity.MAX_AWAY_SECONDS`, a constant in code; this column
is only the switch.

It exists twice for the reason the other two do. On `assignments` it is the
teacher's choice; on `sessions` it is that choice **frozen when the student
started**, so changing a case cannot change the rules under somebody already
working.

Both tables carry the next link in the existing chain of CHECKs: the budget
submits a session, so it cannot be on where submitting is off —
`integrity_away_limit = false OR integrity_auto_submit = true` — just as
auto-submit cannot be on without recording.

`server_default false` on both, so every case and session that exists before
this revision keeps exactly the rules it had. New cases take the school's
default, which is on.

Revision ID: e8a3c51d9f02
Revises: d2b6f80a4c17
Create Date: 2026-11-27 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e8a3c51d9f02'
down_revision = 'd2b6f80a4c17'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('assignments', schema=None) as batch_op:
        batch_op.add_column(sa.Column('integrity_away_limit', sa.Boolean(),
                                      server_default=sa.text('false'), nullable=False))
        batch_op.create_check_constraint(
            'ck_assignments_away_limit_needs_auto_submit',
            'integrity_away_limit = false OR integrity_auto_submit = true')

    with op.batch_alter_table('sessions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('integrity_away_limit', sa.Boolean(),
                                      server_default=sa.text('false'), nullable=False))
        batch_op.create_check_constraint(
            'ck_sessions_away_limit_needs_auto_submit',
            'integrity_away_limit = false OR integrity_auto_submit = true')


def downgrade():
    with op.batch_alter_table('sessions', schema=None) as batch_op:
        batch_op.drop_constraint('ck_sessions_away_limit_needs_auto_submit', type_='check')
        batch_op.drop_column('integrity_away_limit')

    with op.batch_alter_table('assignments', schema=None) as batch_op:
        batch_op.drop_constraint('ck_assignments_away_limit_needs_auto_submit', type_='check')
        batch_op.drop_column('integrity_away_limit')
