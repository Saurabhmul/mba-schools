"""Model usage, and what case extraction produces.

Additive throughout: one table and six nullable columns. An instance still
serving during the deploy never meets a missing column, and nothing existing is
rewritten.

`llm_usage` records one row per model call. Tokens are stored; **cost is not**.
acharya-ai stores a computed figure because it buys millions of tokens for its
question bank and needs the attribution; here the tokens are the durable fact
and prices change, so a stored number would quietly become wrong. Phase 5's
per-tenant ceiling works on tokens.

The six case columns are what extraction leaves behind. Two are worth noticing:

`summary` and `topics` exist for Phase 3's input validator, which decides
whether a student's message belongs in this lab at all and cannot be handed the
whole case to do it.

`reviewed_at` / `reviewed_by_user_id` are the teacher's confirmation that the
parse is right. Nothing becomes an assignment before it is set -- "parsing is an
aid; the teacher is the authority" -- and recording who confirmed it is the
same governance answer as the licence confirmation beside it.

Revision ID: fec855775559
Revises: be2ed1fa7937
Create Date: 2026-11-01

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'fec855775559'
down_revision = 'be2ed1fa7937'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('llm_usage',
    sa.Column('id', sa.BigInteger(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=True),
    sa.Column('task', sa.String(length=60), nullable=False),
    sa.Column('provider', sa.String(length=40), nullable=False),
    sa.Column('model', sa.String(length=80), nullable=False),
    sa.Column('input_tokens', sa.Integer(), nullable=False),
    sa.Column('output_tokens', sa.Integer(), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('used_fallback', sa.Boolean(), nullable=False),
    sa.Column('latency_ms', sa.Integer(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('target_type', sa.String(length=40), nullable=True),
    sa.Column('target_id', sa.String(length=60), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint("status IN ('ok','failed')", name='ck_llm_usage_status'),
    sa.CheckConstraint('input_tokens >= 0 AND output_tokens >= 0', name='ck_llm_usage_tokens_nonneg'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('llm_usage', schema=None) as batch_op:
        batch_op.create_index('ix_llm_usage_task_created', ['task', 'created_at'], unique=False)
        batch_op.create_index('ix_llm_usage_tenant_created', ['tenant_id', 'created_at'], unique=False)

    with op.batch_alter_table('cases', schema=None) as batch_op:
        batch_op.add_column(sa.Column('extracted_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('extraction_error', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('summary', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('topics', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('reviewed_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('reviewed_by_user_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_cases_reviewed_by', 'users', ['reviewed_by_user_id'], ['id'], ondelete='SET NULL')



def downgrade():
    with op.batch_alter_table('cases', schema=None) as batch_op:
        batch_op.drop_constraint('fk_cases_reviewed_by', type_='foreignkey')
        batch_op.drop_column('reviewed_by_user_id')
        batch_op.drop_column('reviewed_at')
        batch_op.drop_column('topics')
        batch_op.drop_column('summary')
        batch_op.drop_column('extraction_error')
        batch_op.drop_column('extracted_at')

    with op.batch_alter_table('llm_usage', schema=None) as batch_op:
        batch_op.drop_index('ix_llm_usage_tenant_created')
        batch_op.drop_index('ix_llm_usage_task_created')

    op.drop_table('llm_usage')
