"""Per-language branch names (Arabic primary; EN/ZH required for new entries, Arabic fallback for legacy rows)."""
from alembic import op
import sqlalchemy as sa

revision = '0110_branch_localized_names'
down_revision = '0109_employee_latin_name'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('branches', sa.Column('name_en', sa.String(100), nullable=True))
    op.add_column('branches', sa.Column('name_zh', sa.String(100), nullable=True))


def downgrade():
    op.drop_column('branches', 'name_zh')
    op.drop_column('branches', 'name_en')
