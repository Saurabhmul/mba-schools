"""Login attempts, for the sign-in throttle.

One table, separate from this phase's main revision because it belongs to the
throttle rather than to the data model, and because the shape of a rate limiter
is the kind of thing that gets revisited.

DB-backed rather than Redis: there is one datastore, and this would be the only
reason to run a second. The throttle fails open -- if this table cannot be
read, sign-in proceeds -- so the cost of that choice is bounded.

The index is (scope, key, created_at), which is exactly the count query the
throttle runs: how many failures for this account, or this address, since a
cutoff.

Revision ID: be2ed1fa7937
Revises: 4ddb19535bc5
Create Date: 2026-11-01

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'be2ed1fa7937'
down_revision = '4ddb19535bc5'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('login_attempts',
    sa.Column('id', sa.BigInteger(), nullable=False),
    sa.Column('scope', sa.String(length=20), nullable=False),
    sa.Column('key', sa.String(length=320), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('login_attempts', schema=None) as batch_op:
        batch_op.create_index('ix_login_attempts_scope_key_created', ['scope', 'key', 'created_at'], unique=False)



def downgrade():
    with op.batch_alter_table('login_attempts', schema=None) as batch_op:
        batch_op.drop_index('ix_login_attempts_scope_key_created')

    op.drop_table('login_attempts')
