"""A grant the automatic pass proved due for exclusion, waiting for HR's reviewed exclusion.

The pass marks, it does not record (Main, 9 Dec 2026): the carry window is HR's decision for each employee, so the
automatic pass writes the day a grant became due and the reviewed manual screen records the exclusion itself. No row
is written here, so a fresh database still holds only its own three tables (Mo, 27 Nov 2026).

Revision ID: 0144_carry_expiry_due
Revises: 0143_system_principals
"""
import sqlalchemy as sa
from alembic import op

revision = '0144_carry_expiry_due'
down_revision = '0143_system_principals'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('leave_carry_expiry_due',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('employee_id', sa.Integer(), sa.ForeignKey('employees.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('leave_type_id', sa.Integer(), sa.ForeignKey('leave_types.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('grant_kind', sa.String(16), nullable=False),
        sa.Column('grant_id', sa.String(64), nullable=False),
        sa.Column('due_on', sa.Date(), nullable=False),
        sa.Column('marked_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.UniqueConstraint('grant_kind', 'grant_id', name='uq_carry_expiry_due_grant'),
        sa.CheckConstraint("grant_kind IN ('carry','annual')", name='ck_carry_expiry_due_kind'))


def downgrade():
    op.drop_table('leave_carry_expiry_due')
