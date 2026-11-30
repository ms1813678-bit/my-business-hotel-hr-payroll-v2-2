"""Per-language department and job-title names (AR stays primary; EN/ZH optional, Arabic fallback)."""
from alembic import op
import sqlalchemy as sa

revision = '0108_localized_names'
down_revision = '0107_payroll_register_marks'
branch_labels = None
depends_on = None

COLUMNS = (
    ('departments', 'name_en', 100), ('departments', 'name_zh', 100),
    ('employees', 'position_en', 120), ('employees', 'position_zh', 120),
    ('payroll_items', 'department_name_en_snapshot', 100), ('payroll_items', 'department_name_zh_snapshot', 100),
    ('payroll_items', 'position_en_snapshot', 120), ('payroll_items', 'position_zh_snapshot', 120),
)


def upgrade():
    for table, name, size in COLUMNS:
        op.add_column(table, sa.Column(name, sa.String(size), nullable=True))


def downgrade():
    for table, name, _ in reversed(COLUMNS):
        op.drop_column(table, name)
