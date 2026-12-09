"""A named system identity for the automatic expiry pass, outside admin_accounts.

admin_accounts is deliberately single-account (uq_admin_accounts_singleton_key, ck ... singleton_key = 1,
and a trigger that refuses to delete the sole account), so a system actor cannot live there without
dismantling that invariant. It gets its own narrow table instead: one purpose, never a login, never an
administrator. The row is not written here: app.system_guard.ensure_system_principal creates it the first time a pass
has a grant to mark, so a fresh database holds no data row (Mo, 27 Nov 2026).

Revision ID: 0143_system_principals
Revises: 0142_leave_ledger_year_key
"""
import sqlalchemy as sa
from alembic import op

revision = '0143_system_principals'
down_revision = '0142_leave_ledger_year_key'
branch_labels = None
depends_on = None

NAME = 'system:expiry'
PURPOSE = 'leave_carry_expiry'


def upgrade():
    op.create_table('system_principals',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('name', sa.String(80), nullable=False, unique=True),
        sa.Column('purpose', sa.String(80), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.CheckConstraint("length(trim(name)) > 0", name='ck_system_principals_name'),
        sa.CheckConstraint("length(trim(purpose)) > 0", name='ck_system_principals_purpose'))


def downgrade():
    op.drop_table('system_principals')
