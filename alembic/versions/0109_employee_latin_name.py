"""Employee Latin-letter name (Arabic UI shows full_name; EN and ZH UIs show full_name_latin, Arabic fallback for legacy rows)."""
from alembic import op
import sqlalchemy as sa

revision = '0109_employee_latin_name'
down_revision = '0108_localized_names'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('employees', sa.Column('full_name_latin', sa.String(200), nullable=True))
    op.add_column('payroll_items', sa.Column('employee_name_latin_snapshot', sa.String(200), nullable=True))


def downgrade():
    op.drop_column('payroll_items', 'employee_name_latin_snapshot')
    op.drop_column('employees', 'full_name_latin')
