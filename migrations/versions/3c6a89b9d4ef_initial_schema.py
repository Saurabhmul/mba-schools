"""The initial schema: tenants, cases, the audit log and the durable job queue.

Four tables, and the choice of which four is deliberate. Phase 1A builds the
foundation, not the product, so this carries the two pure-infrastructure tables
plus the minimum needed to prove the retention sweep really deletes a case.
``users``, ``cohorts`` and the rest of the case model arrive in 1B and 2 as
additive revisions.

Three things here are enforced by the database rather than by application code,
because each is a rule that would be expensive to discover had been broken:

* ``ck_jobs_claim_pairing`` -- a job is ``processing`` exactly when it names a
  claimant. A half-written claim therefore cannot look runnable, which is what
  lets two workers race the same row safely.
* ``ck_cases_licence_pairing`` -- both halves of the licence confirmation are
  present, or neither. A case recorded as confirmed by nobody, or at no time, is
  not a state the governance answer can survive.
* ``ck_tenants_retention_months`` -- 6, 12 or 24, matching the only three
  choices the console offers. A fourth value would silently mean a retention
  date nobody chose.

The three partial indexes exist because each supports a query that runs forever
against a table that only grows: the retention sweep over expired cases, the job
claim over pending rows, and the reaper over stale heartbeats. Finished jobs will
vastly outnumber pending ones, and a case with no retention date is never a
candidate, so in both cases the partial form is the whole point.

Revision ID: 3c6a89b9d4ef
Revises:
Create Date: 2026-10-31

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '3c6a89b9d4ef'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('tenants',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('slug', sa.String(length=80), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('retention_months', sa.Integer(), nullable=False),
    sa.Column('data_region', sa.String(length=40), nullable=False),
    sa.Column('dek_wrapped', sa.Text(), nullable=True),
    sa.Column('settings', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint("status IN ('active','disabled')", name='ck_tenants_status'),
    sa.CheckConstraint('retention_months IN (6,12,24)', name='ck_tenants_retention_months'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('slug', name='uq_tenants_slug')
    )
    with op.batch_alter_table('tenants', schema=None) as batch_op:
        batch_op.create_index('ix_tenants_status', ['status'], unique=False)

    op.create_table('audit_log',
    sa.Column('id', sa.BigInteger(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=True),
    sa.Column('actor_kind', sa.String(length=20), nullable=False),
    sa.Column('actor_user_id', sa.Integer(), nullable=True),
    sa.Column('action', sa.String(length=120), nullable=False),
    sa.Column('target_type', sa.String(length=60), nullable=True),
    sa.Column('target_id', sa.String(length=60), nullable=True),
    sa.Column('meta', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('ip', sa.String(length=60), nullable=True),
    sa.Column('user_agent', sa.String(length=500), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint("(actor_kind = 'user' AND actor_user_id IS NOT NULL) OR (actor_kind <> 'user')", name='ck_audit_log_user_actor_has_id'),
    sa.CheckConstraint("actor_kind IN ('user','student','system')", name='ck_audit_log_actor_kind'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('audit_log', schema=None) as batch_op:
        batch_op.create_index('ix_audit_log_action_created', ['action', 'created_at'], unique=False)
        batch_op.create_index('ix_audit_log_target', ['target_type', 'target_id'], unique=False)
        batch_op.create_index('ix_audit_log_tenant_created', ['tenant_id', 'created_at'], unique=False)

    op.create_table('cases',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=400), nullable=False),
    sa.Column('original_filename', sa.String(length=400), nullable=False),
    sa.Column('source_format', sa.String(length=10), nullable=False),
    sa.Column('byte_size', sa.BigInteger(), nullable=False),
    sa.Column('page_count', sa.Integer(), nullable=True),
    sa.Column('storage_key', sa.String(length=500), nullable=False),
    sa.Column('data_region', sa.String(length=40), nullable=False),
    sa.Column('from_scan', sa.Boolean(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('licence_confirmed_by_user_id', sa.Integer(), nullable=True),
    sa.Column('licence_confirmed_at', sa.DateTime(), nullable=True),
    sa.Column('retention_until', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint("source_format IN ('pdf','docx')", name='ck_cases_source_format'),
    sa.CheckConstraint("status IN ('uploaded','extracting','extracted','confirmed','failed')", name='ck_cases_status'),
    sa.CheckConstraint('(licence_confirmed_by_user_id IS NULL) = (licence_confirmed_at IS NULL)', name='ck_cases_licence_pairing'),
    sa.CheckConstraint('byte_size >= 0', name='ck_cases_byte_size_nonneg'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('storage_key', name='uq_cases_storage_key')
    )
    with op.batch_alter_table('cases', schema=None) as batch_op:
        batch_op.create_index('ix_cases_retention_due', ['retention_until'], unique=False, postgresql_where=sa.text('retention_until IS NOT NULL'))
        batch_op.create_index('ix_cases_tenant_id', ['tenant_id'], unique=False)
        batch_op.create_index('ix_cases_tenant_status', ['tenant_id', 'status'], unique=False)

    op.create_table('jobs',
    sa.Column('id', sa.BigInteger(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=True),
    sa.Column('kind', sa.String(length=60), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('checkpoint', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('result', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('max_attempts', sa.Integer(), nullable=False),
    sa.Column('run_after', sa.DateTime(), nullable=False),
    sa.Column('claimed_at', sa.DateTime(), nullable=True),
    sa.Column('claimed_by', sa.String(length=120), nullable=True),
    sa.Column('heartbeat_at', sa.DateTime(), nullable=True),
    sa.Column('started_at', sa.DateTime(), nullable=True),
    sa.Column('finished_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint("(status = 'processing') = (claimed_by IS NOT NULL)", name='ck_jobs_claim_pairing'),
    sa.CheckConstraint("status IN ('pending','processing','ready','failed')", name='ck_jobs_status'),
    sa.CheckConstraint('attempts >= 0', name='ck_jobs_attempts_nonneg'),
    sa.CheckConstraint('max_attempts >= 1', name='ck_jobs_max_attempts_positive'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('jobs', schema=None) as batch_op:
        batch_op.create_index('ix_jobs_claimable', ['kind', 'run_after'], unique=False, postgresql_where=sa.text("status = 'pending'"))
        batch_op.create_index('ix_jobs_heartbeat', ['heartbeat_at'], unique=False, postgresql_where=sa.text("status = 'processing'"))
        batch_op.create_index('ix_jobs_tenant_kind', ['tenant_id', 'kind'], unique=False)



def downgrade():
    with op.batch_alter_table('jobs', schema=None) as batch_op:
        batch_op.drop_index('ix_jobs_tenant_kind')
        batch_op.drop_index('ix_jobs_heartbeat', postgresql_where=sa.text("status = 'processing'"))
        batch_op.drop_index('ix_jobs_claimable', postgresql_where=sa.text("status = 'pending'"))

    op.drop_table('jobs')
    with op.batch_alter_table('cases', schema=None) as batch_op:
        batch_op.drop_index('ix_cases_tenant_status')
        batch_op.drop_index('ix_cases_tenant_id')
        batch_op.drop_index('ix_cases_retention_due', postgresql_where=sa.text('retention_until IS NOT NULL'))

    op.drop_table('cases')
    with op.batch_alter_table('audit_log', schema=None) as batch_op:
        batch_op.drop_index('ix_audit_log_tenant_created')
        batch_op.drop_index('ix_audit_log_target')
        batch_op.drop_index('ix_audit_log_action_created')

    op.drop_table('audit_log')
    with op.batch_alter_table('tenants', schema=None) as batch_op:
        batch_op.drop_index('ix_tenants_status')

    op.drop_table('tenants')
