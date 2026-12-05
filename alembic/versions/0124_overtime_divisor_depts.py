"""Let HR name the departments whose overtime rate divides by 9 hours.

Mo's decision, 5 Dec 2026 through Main: one overtime divisor for every case, 8 hours, and 9 for the
maintenance department only. The departments are HR's own data and their names vary, so the choice is a
saved setting on the policy screen. Until HR saves one, the departments whose name holds "صيانة" or
"Maintenance" count; a saved row wins, even an empty one.
"""
from alembic import op
import sqlalchemy as sa

revision = '0124_overtime_divisor_depts'
down_revision = '0123_advance_exception_100'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'overtime_divisor_settings',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('department_ids', sa.Text(), nullable=False, server_default=''),
        sa.Column('saved_by', sa.String(length=80), nullable=False),
        sa.Column('saved_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('reason', sa.Text(), nullable=True),
    )


def downgrade():
    op.drop_table('overtime_divisor_settings')
