"""The cached summary of a long conversation.

Two nullable columns. Additive, like everything after the first revision.

Cases are long and conversations get long too. Past about twenty turns the
oldest are replaced by a short factual summary so the case text, the rails and
every committed position can stay in context — those three are never dropped,
whatever the length.

The summary is **generated once and cached** here rather than per turn:
regenerating it every turn would cost a model call per turn for text that does
not change, and would let the summary drift between turns of one conversation.

`context_summary_through_turn` is the part that matters for the record. **No
silent truncation**: these columns are how a transcript read years later says
that the conversation was compressed and how far, rather than implying the
model had the whole thing in front of it.

Revision ID: a1519a4e098e
Revises: fec855775559
Create Date: 2026-11-01

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a1519a4e098e'
down_revision = 'fec855775559'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('sessions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('context_summary', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('context_summary_through_turn', sa.Integer(), nullable=True))



def downgrade():
    with op.batch_alter_table('sessions', schema=None) as batch_op:
        batch_op.drop_column('context_summary_through_turn')
        batch_op.drop_column('context_summary')

