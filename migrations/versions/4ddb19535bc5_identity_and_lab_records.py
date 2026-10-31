"""Identity, cohorts, assignments and the lab's own records.

Eighteen tables and the two foreign keys the initial revision deferred, as one
revision -- because every screen in Phase 1B is built against the real data
model and most of them read more than one of these. Splitting it would mean a
migration that leaves the product unable to render a screen.

Five constraints here encode product rules that are expensive to discover have
been broken:

* ``ck_users_role_tenant_pairing`` -- a platform admin belongs to no
  university; everybody else belongs to exactly one.
* ``uq_users_email_lower`` -- a functional unique index on
  ``lower(btrim(email))``. Case-sensitive would make Helen.Marsh@ and
  helen.marsh@ two accounts.
* ``ck_sessions_submitted_pairing`` -- submit is what locks a session, so a
  locked session always has a submission time and an open one never does.
  "Is this locked" is then never a guess.
* ``ck_assignments_published_is_complete`` -- a published assignment has a
  cohort and a window. A draft need not.
* ``ck_guardrail_configs_interaction_mode`` -- only ``text``. Voice is out of
  v1 scope but the modules document says not to design the schema without it,
  so the column exists and the CHECK is the scope boundary. Widening that one
  predicate is the whole migration when voice ships.

``ck_evaluations_*`` allow 1-5 **or NULL** per dimension. NULL means the
session was too short to read that dimension, which is not the same as scoring
it badly, and the rubric prompt is told to return null rather than guess.

The two deferred foreign keys are deliberately asymmetric.
``audit_log.actor_user_id`` is SET NULL: an audit row must outlive the account
that made it. ``cases.licence_confirmed_by_user_id`` is RESTRICT: a licence
attestation by nobody is not a state the governance answer survives.

Revision ID: 4ddb19535bc5
Revises: 3c6a89b9d4ef
Create Date: 2026-11-01

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '4ddb19535bc5'
down_revision = '3c6a89b9d4ef'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('users',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=True),
    sa.Column('email', sa.String(length=320), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('role', sa.String(length=30), nullable=False),
    sa.Column('password_hash', sa.String(length=255), nullable=True),
    sa.Column('password_encrypted', sa.Text(), nullable=True),
    sa.Column('force_password_change', sa.Boolean(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('last_login_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint("(role = 'platform_admin' AND tenant_id IS NULL) OR (role <> 'platform_admin' AND tenant_id IS NOT NULL)", name='ck_users_role_tenant_pairing'),
    sa.CheckConstraint("role IN ('platform_admin','university_admin','faculty','student')", name='ck_users_role'),
    sa.CheckConstraint("status IN ('active','inactive')", name='ck_users_status'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.create_index('ix_users_tenant_role', ['tenant_id', 'role'], unique=False)
        batch_op.create_index('ix_users_tenant_status', ['tenant_id', 'status'], unique=False)
        batch_op.create_index('uq_users_email_lower', [sa.literal_column('lower(btrim(email))')], unique=True)

    op.create_table('cohorts',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('programme', sa.String(length=200), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('created_by_user_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint("status IN ('enabled','disabled')", name='ck_cohorts_status'),
    sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'name', name='uq_cohorts_tenant_name')
    )
    with op.batch_alter_table('cohorts', schema=None) as batch_op:
        batch_op.create_index('ix_cohorts_tenant_id', ['tenant_id'], unique=False)

    op.create_table('guardrail_configs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('explain_concepts', sa.Boolean(), nullable=False),
    sa.Column('case_background', sa.Boolean(), nullable=False),
    sa.Column('challenge_strength', sa.String(length=20), nullable=False),
    sa.Column('allow_outside_info', sa.Boolean(), nullable=False),
    sa.Column('require_position_first', sa.Boolean(), nullable=False),
    sa.Column('comment_on_writing', sa.Boolean(), nullable=False),
    sa.Column('drafting', sa.String(length=20), nullable=False),
    sa.Column('interaction_mode', sa.String(length=20), nullable=False),
    sa.Column('created_by_user_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint("challenge_strength IN ('light','moderate','forceful')", name='ck_guardrail_configs_challenge'),
    sa.CheckConstraint("drafting IN ('off','dictation','student_material','full_conversation')", name='ck_guardrail_configs_drafting'),
    sa.CheckConstraint("interaction_mode = 'text'", name='ck_guardrail_configs_interaction_mode'),
    sa.CheckConstraint('version >= 1', name='ck_guardrail_configs_version'),
    sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('guardrail_configs', schema=None) as batch_op:
        batch_op.create_index('ix_guardrail_configs_tenant', ['tenant_id'], unique=False)

    op.create_table('assignments',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=False),
    sa.Column('case_id', sa.Integer(), nullable=False),
    sa.Column('cohort_id', sa.Integer(), nullable=True),
    sa.Column('guardrail_config_id', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=300), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('opens_at', sa.DateTime(), nullable=True),
    sa.Column('closes_at', sa.DateTime(), nullable=True),
    sa.Column('time_limit_minutes', sa.Integer(), nullable=True),
    sa.Column('retention_months', sa.Integer(), nullable=False),
    sa.Column('created_by_user_id', sa.Integer(), nullable=True),
    sa.Column('published_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint("status = 'draft' OR (cohort_id IS NOT NULL AND opens_at IS NOT NULL AND closes_at IS NOT NULL)", name='ck_assignments_published_is_complete'),
    sa.CheckConstraint("status IN ('draft','published')", name='ck_assignments_status'),
    sa.CheckConstraint('closes_at IS NULL OR opens_at IS NULL OR closes_at > opens_at', name='ck_assignments_window_order'),
    sa.CheckConstraint('retention_months IN (6,12,24)', name='ck_assignments_retention_months'),
    sa.CheckConstraint('time_limit_minutes IS NULL OR time_limit_minutes > 0', name='ck_assignments_time_limit'),
    sa.ForeignKeyConstraint(['case_id'], ['cases.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['cohort_id'], ['cohorts.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['guardrail_config_id'], ['guardrail_configs.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('assignments', schema=None) as batch_op:
        batch_op.create_index('ix_assignments_cohort', ['cohort_id'], unique=False)
        batch_op.create_index('ix_assignments_tenant_status', ['tenant_id', 'status'], unique=False)

    op.create_table('case_exhibits',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=False),
    sa.Column('case_id', sa.Integer(), nullable=False),
    sa.Column('label', sa.String(length=120), nullable=True),
    sa.Column('caption', sa.Text(), nullable=True),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('content', sa.Text(), nullable=True),
    sa.Column('page_number', sa.Integer(), nullable=True),
    sa.Column('read_by', sa.String(length=20), nullable=False),
    sa.Column('ordinal', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint("kind IN ('table','chart','image','text')", name='ck_case_exhibits_kind'),
    sa.CheckConstraint("read_by IN ('text','vision','teacher')", name='ck_case_exhibits_read_by'),
    sa.ForeignKeyConstraint(['case_id'], ['cases.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('case_exhibits', schema=None) as batch_op:
        batch_op.create_index('ix_case_exhibits_case', ['case_id', 'ordinal'], unique=False)
        batch_op.create_index('ix_case_exhibits_tenant', ['tenant_id'], unique=False)

    op.create_table('case_pages',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=False),
    sa.Column('case_id', sa.Integer(), nullable=False),
    sa.Column('page_number', sa.Integer(), nullable=False),
    sa.Column('text', sa.Text(), nullable=True),
    sa.Column('image_storage_key', sa.String(length=500), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint('page_number >= 1', name='ck_case_pages_page_number'),
    sa.ForeignKeyConstraint(['case_id'], ['cases.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('case_id', 'page_number', name='uq_case_pages_case_page')
    )
    with op.batch_alter_table('case_pages', schema=None) as batch_op:
        batch_op.create_index('ix_case_pages_tenant', ['tenant_id'], unique=False)

    op.create_table('case_questions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=False),
    sa.Column('case_id', sa.Integer(), nullable=False),
    sa.Column('number', sa.Integer(), nullable=False),
    sa.Column('short_title', sa.String(length=300), nullable=True),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('origin', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint("origin IN ('extracted','teacher_written')", name='ck_case_questions_origin'),
    sa.ForeignKeyConstraint(['case_id'], ['cases.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('case_questions', schema=None) as batch_op:
        batch_op.create_index('ix_case_questions_case', ['case_id', 'number'], unique=False)
        batch_op.create_index('ix_case_questions_tenant', ['tenant_id'], unique=False)

    op.create_table('cohort_members',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('cohort_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['cohort_id'], ['cohorts.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('cohort_id', 'user_id', name='uq_cohort_members')
    )
    with op.batch_alter_table('cohort_members', schema=None) as batch_op:
        batch_op.create_index('ix_cohort_members_user', ['user_id'], unique=False)

    op.create_table('assignment_questions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('assignment_id', sa.Integer(), nullable=False),
    sa.Column('case_question_id', sa.Integer(), nullable=False),
    sa.Column('ordinal', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['assignment_id'], ['assignments.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['case_question_id'], ['case_questions.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('assignment_id', 'case_question_id', name='uq_assignment_questions')
    )
    op.create_table('sessions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=False),
    sa.Column('assignment_id', sa.Integer(), nullable=False),
    sa.Column('student_user_id', sa.Integer(), nullable=False),
    sa.Column('guardrail_config_id', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('started_at', sa.DateTime(), nullable=True),
    sa.Column('deadline_at', sa.DateTime(), nullable=True),
    sa.Column('submitted_at', sa.DateTime(), nullable=True),
    sa.Column('evaluated_at', sa.DateTime(), nullable=True),
    sa.Column('published_at', sa.DateTime(), nullable=True),
    sa.Column('turn_count', sa.Integer(), nullable=False),
    sa.Column('extraction_attempt_count', sa.Integer(), nullable=False),
    sa.Column('guardrail_stop_count', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint("(status IN ('submitted','evaluated','published')) = (submitted_at IS NOT NULL)", name='ck_sessions_submitted_pairing'),
    sa.CheckConstraint("status <> 'published' OR evaluated_at IS NOT NULL", name='ck_sessions_published_implies_evaluated'),
    sa.CheckConstraint("status IN ('not_started','in_progress','submitted','evaluated','published')", name='ck_sessions_status'),
    sa.ForeignKeyConstraint(['assignment_id'], ['assignments.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['guardrail_config_id'], ['guardrail_configs.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['student_user_id'], ['users.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('assignment_id', 'student_user_id', name='uq_sessions_assignment_student')
    )
    with op.batch_alter_table('sessions', schema=None) as batch_op:
        batch_op.create_index('ix_sessions_assignment', ['assignment_id'], unique=False)
        batch_op.create_index('ix_sessions_student', ['student_user_id'], unique=False)
        batch_op.create_index('ix_sessions_tenant_status', ['tenant_id', 'status'], unique=False)

    op.create_table('documents',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=False),
    sa.Column('session_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['session_id'], ['sessions.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('session_id', name='uq_documents_session')
    )
    with op.batch_alter_table('documents', schema=None) as batch_op:
        batch_op.create_index('ix_documents_tenant', ['tenant_id'], unique=False)

    op.create_table('evaluations',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=False),
    sa.Column('session_id', sa.Integer(), nullable=False),
    sa.Column('commitment', sa.Integer(), nullable=True),
    sa.Column('defence', sa.Integer(), nullable=True),
    sa.Column('evidence', sa.Integer(), nullable=True),
    sa.Column('independence', sa.Integer(), nullable=True),
    sa.Column('tradeoffs', sa.Integer(), nullable=True),
    sa.Column('justifications', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('overall_note', sa.Text(), nullable=True),
    sa.Column('position_movement', sa.Text(), nullable=True),
    sa.Column('student_authored_fraction', sa.Float(), nullable=True),
    sa.Column('prompt_version', sa.String(length=40), nullable=True),
    sa.Column('model_id', sa.String(length=80), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint('commitment IS NULL OR (commitment BETWEEN 1 AND 5)', name='ck_evaluations_commitment'),
    sa.CheckConstraint('defence IS NULL OR (defence BETWEEN 1 AND 5)', name='ck_evaluations_defence'),
    sa.CheckConstraint('evidence IS NULL OR (evidence BETWEEN 1 AND 5)', name='ck_evaluations_evidence'),
    sa.CheckConstraint('independence IS NULL OR (independence BETWEEN 1 AND 5)', name='ck_evaluations_independence'),
    sa.CheckConstraint('student_authored_fraction IS NULL OR (student_authored_fraction BETWEEN 0 AND 1)', name='ck_evaluations_authored_fraction'),
    sa.CheckConstraint('tradeoffs IS NULL OR (tradeoffs BETWEEN 1 AND 5)', name='ck_evaluations_tradeoffs'),
    sa.ForeignKeyConstraint(['session_id'], ['sessions.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('session_id', name='uq_evaluations_session')
    )
    with op.batch_alter_table('evaluations', schema=None) as batch_op:
        batch_op.create_index('ix_evaluations_tenant', ['tenant_id'], unique=False)

    op.create_table('positions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=False),
    sa.Column('session_id', sa.Integer(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('committed_at_turn', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint('version >= 1', name='ck_positions_version'),
    sa.ForeignKeyConstraint(['session_id'], ['sessions.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('session_id', 'version', name='uq_positions_session_version')
    )
    with op.batch_alter_table('positions', schema=None) as batch_op:
        batch_op.create_index('ix_positions_tenant', ['tenant_id'], unique=False)

    op.create_table('provenance_checks',
    sa.Column('id', sa.BigInteger(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=False),
    sa.Column('session_id', sa.Integer(), nullable=False),
    sa.Column('at_turn', sa.Integer(), nullable=False),
    sa.Column('drafting_mode', sa.String(length=20), nullable=False),
    sa.Column('unsupported', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('draft_text', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['session_id'], ['sessions.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('provenance_checks', schema=None) as batch_op:
        batch_op.create_index('ix_provenance_checks_session', ['session_id'], unique=False)
        batch_op.create_index('ix_provenance_checks_tenant', ['tenant_id'], unique=False)

    op.create_table('turns',
    sa.Column('id', sa.BigInteger(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=False),
    sa.Column('session_id', sa.Integer(), nullable=False),
    sa.Column('ordinal', sa.Integer(), nullable=False),
    sa.Column('role', sa.String(length=20), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('rails', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('move', sa.String(length=40), nullable=True),
    sa.Column('extraction', sa.Boolean(), nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('raw_meta', sa.Text(), nullable=True),
    sa.Column('input_verdict', sa.String(length=20), nullable=True),
    sa.Column('output_passed', sa.Boolean(), nullable=True),
    sa.Column('output_violations', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('regenerated', sa.Boolean(), nullable=False),
    sa.Column('used_fallback', sa.Boolean(), nullable=False),
    sa.Column('prompt_version', sa.String(length=40), nullable=True),
    sa.Column('config_version', sa.Integer(), nullable=True),
    sa.Column('model_id', sa.String(length=80), nullable=True),
    sa.Column('provider_region', sa.String(length=40), nullable=True),
    sa.Column('input_tokens', sa.Integer(), nullable=True),
    sa.Column('output_tokens', sa.Integer(), nullable=True),
    sa.Column('latency_ms', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint("role = 'copilot' OR (move IS NULL AND rails IS NULL)", name='ck_turns_student_has_no_meta'),
    sa.CheckConstraint("role IN ('student','copilot')", name='ck_turns_role'),
    sa.CheckConstraint('ordinal >= 1', name='ck_turns_ordinal'),
    sa.ForeignKeyConstraint(['session_id'], ['sessions.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('session_id', 'ordinal', name='uq_turns_session_ordinal')
    )
    with op.batch_alter_table('turns', schema=None) as batch_op:
        batch_op.create_index('ix_turns_extraction', ['tenant_id'], unique=False, postgresql_where=sa.text('extraction'))
        batch_op.create_index('ix_turns_session', ['session_id', 'ordinal'], unique=False)
        batch_op.create_index('ix_turns_tenant', ['tenant_id'], unique=False)

    op.create_table('document_blocks',
    sa.Column('id', sa.BigInteger(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=False),
    sa.Column('document_id', sa.Integer(), nullable=False),
    sa.Column('ordinal', sa.Integer(), nullable=False),
    sa.Column('author', sa.String(length=30), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint("author IN ('student_typed','student_dictated','ai_drafted','ai_edited')", name='ck_document_blocks_author'),
    sa.ForeignKeyConstraint(['document_id'], ['documents.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('document_id', 'ordinal', name='uq_document_blocks_ordinal')
    )
    with op.batch_alter_table('document_blocks', schema=None) as batch_op:
        batch_op.create_index('ix_document_blocks_document', ['document_id', 'ordinal'], unique=False)
        batch_op.create_index('ix_document_blocks_tenant', ['tenant_id'], unique=False)

    op.create_table('document_snapshots',
    sa.Column('id', sa.BigInteger(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=False),
    sa.Column('document_id', sa.Integer(), nullable=False),
    sa.Column('at_turn', sa.Integer(), nullable=False),
    sa.Column('blocks', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['document_id'], ['documents.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('document_snapshots', schema=None) as batch_op:
        batch_op.create_index('ix_document_snapshots_document', ['document_id', 'created_at'], unique=False)
        batch_op.create_index('ix_document_snapshots_tenant', ['tenant_id'], unique=False)

    op.create_table('evaluation_overrides',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=False),
    sa.Column('evaluation_id', sa.Integer(), nullable=False),
    sa.Column('dimension', sa.String(length=30), nullable=False),
    sa.Column('original_value', sa.Integer(), nullable=True),
    sa.Column('override_value', sa.Integer(), nullable=False),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('overridden_by_user_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint("dimension IN ('commitment','defence','evidence','independence','tradeoffs')", name='ck_evaluation_overrides_dimension'),
    sa.CheckConstraint('override_value BETWEEN 1 AND 5', name='ck_evaluation_overrides_value'),
    sa.ForeignKeyConstraint(['evaluation_id'], ['evaluations.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['overridden_by_user_id'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('evaluation_id', 'dimension', name='uq_evaluation_overrides_dimension')
    )
    with op.batch_alter_table('evaluation_overrides', schema=None) as batch_op:
        batch_op.create_index('ix_evaluation_overrides_tenant', ['tenant_id'], unique=False)

    with op.batch_alter_table('audit_log', schema=None) as batch_op:
        batch_op.create_foreign_key('fk_audit_log_actor_user_id', 'users', ['actor_user_id'], ['id'], ondelete='SET NULL')

    with op.batch_alter_table('cases', schema=None) as batch_op:
        batch_op.create_foreign_key('fk_cases_licence_confirmed_by', 'users', ['licence_confirmed_by_user_id'], ['id'], ondelete='RESTRICT')



def downgrade():
    # The two foreign keys this revision added to pre-existing tables have to
    # go before `users` is dropped. Named, because an unnamed constraint cannot
    # be dropped at all -- Alembic compiles it to DROP CONSTRAINT with no name.
    with op.batch_alter_table('cases', schema=None) as batch_op:
        batch_op.drop_constraint('fk_cases_licence_confirmed_by', type_='foreignkey')

    with op.batch_alter_table('audit_log', schema=None) as batch_op:
        batch_op.drop_constraint('fk_audit_log_actor_user_id', type_='foreignkey')

    with op.batch_alter_table('evaluation_overrides', schema=None) as batch_op:
        batch_op.drop_index('ix_evaluation_overrides_tenant')

    op.drop_table('evaluation_overrides')
    with op.batch_alter_table('document_snapshots', schema=None) as batch_op:
        batch_op.drop_index('ix_document_snapshots_tenant')
        batch_op.drop_index('ix_document_snapshots_document')

    op.drop_table('document_snapshots')
    with op.batch_alter_table('document_blocks', schema=None) as batch_op:
        batch_op.drop_index('ix_document_blocks_tenant')
        batch_op.drop_index('ix_document_blocks_document')

    op.drop_table('document_blocks')
    with op.batch_alter_table('turns', schema=None) as batch_op:
        batch_op.drop_index('ix_turns_tenant')
        batch_op.drop_index('ix_turns_session')
        batch_op.drop_index('ix_turns_extraction', postgresql_where=sa.text('extraction'))

    op.drop_table('turns')
    with op.batch_alter_table('provenance_checks', schema=None) as batch_op:
        batch_op.drop_index('ix_provenance_checks_tenant')
        batch_op.drop_index('ix_provenance_checks_session')

    op.drop_table('provenance_checks')
    with op.batch_alter_table('positions', schema=None) as batch_op:
        batch_op.drop_index('ix_positions_tenant')

    op.drop_table('positions')
    with op.batch_alter_table('evaluations', schema=None) as batch_op:
        batch_op.drop_index('ix_evaluations_tenant')

    op.drop_table('evaluations')
    with op.batch_alter_table('documents', schema=None) as batch_op:
        batch_op.drop_index('ix_documents_tenant')

    op.drop_table('documents')
    with op.batch_alter_table('sessions', schema=None) as batch_op:
        batch_op.drop_index('ix_sessions_tenant_status')
        batch_op.drop_index('ix_sessions_student')
        batch_op.drop_index('ix_sessions_assignment')

    op.drop_table('sessions')
    op.drop_table('assignment_questions')
    with op.batch_alter_table('cohort_members', schema=None) as batch_op:
        batch_op.drop_index('ix_cohort_members_user')

    op.drop_table('cohort_members')
    with op.batch_alter_table('case_questions', schema=None) as batch_op:
        batch_op.drop_index('ix_case_questions_tenant')
        batch_op.drop_index('ix_case_questions_case')

    op.drop_table('case_questions')
    with op.batch_alter_table('case_pages', schema=None) as batch_op:
        batch_op.drop_index('ix_case_pages_tenant')

    op.drop_table('case_pages')
    with op.batch_alter_table('case_exhibits', schema=None) as batch_op:
        batch_op.drop_index('ix_case_exhibits_tenant')
        batch_op.drop_index('ix_case_exhibits_case')

    op.drop_table('case_exhibits')
    with op.batch_alter_table('assignments', schema=None) as batch_op:
        batch_op.drop_index('ix_assignments_tenant_status')
        batch_op.drop_index('ix_assignments_cohort')

    op.drop_table('assignments')
    with op.batch_alter_table('guardrail_configs', schema=None) as batch_op:
        batch_op.drop_index('ix_guardrail_configs_tenant')

    op.drop_table('guardrail_configs')
    with op.batch_alter_table('cohorts', schema=None) as batch_op:
        batch_op.drop_index('ix_cohorts_tenant_id')

    op.drop_table('cohorts')
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_index('uq_users_email_lower')
        batch_op.drop_index('ix_users_tenant_status')
        batch_op.drop_index('ix_users_tenant_role')

    op.drop_table('users')
