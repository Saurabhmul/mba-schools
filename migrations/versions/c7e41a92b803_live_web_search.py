"""Live web search: what a grounded reply read, and what it cost.

Four nullable or defaulted columns. Additive, like everything after the first
revision.

Where the teacher allowed information beyond the case, the copilot may now run
a live search. These columns are what makes that explainable afterwards.

`turns.sources` stores a title, a domain, a URI and a retrieval timestamp per
source. **The title and the domain are not redundant with the URI.** The
provider returns a redirect link that stops resolving after about thirty days,
and this table is the record of assessment — a transcript opened years later
still has to say where a claim came from, long after the link is dead.

`turns.search_entry_html` is Google's Search Suggestions markup. Displaying it
alongside a grounded answer is a condition of using Grounding with Google
Search, so it is stored with the turn it belongs to rather than rebuilt later.

`sessions.web_search_count` is the per-session budget, and
`llm_usage.web_searches` is the ledger. Grounding is billed per request rather
than per token, so neither token column on `llm_usage` could account for it.

Revision ID: c7e41a92b803
Revises: a1519a4e098e
Create Date: 2026-11-01

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = 'c7e41a92b803'
down_revision = 'a1519a4e098e'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('turns', schema=None) as batch_op:
        batch_op.add_column(sa.Column('sources', postgresql.JSONB(astext_type=sa.Text()),
                                      nullable=True))
        batch_op.add_column(sa.Column('search_entry_html', sa.Text(), nullable=True))

    with op.batch_alter_table('sessions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('web_search_count', sa.Integer(), nullable=False,
                                      server_default='0'))

    with op.batch_alter_table('llm_usage', schema=None) as batch_op:
        batch_op.add_column(sa.Column('web_searches', sa.Integer(), nullable=False,
                                      server_default='0'))


def downgrade():
    with op.batch_alter_table('llm_usage', schema=None) as batch_op:
        batch_op.drop_column('web_searches')

    with op.batch_alter_table('sessions', schema=None) as batch_op:
        batch_op.drop_column('web_search_count')

    with op.batch_alter_table('turns', schema=None) as batch_op:
        batch_op.drop_column('search_entry_html')
        batch_op.drop_column('sources')
