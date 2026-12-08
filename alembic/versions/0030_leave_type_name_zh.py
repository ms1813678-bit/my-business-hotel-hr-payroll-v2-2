"""optional Chinese display name for leave types

Revision ID: 0030_leave_type_name_zh
Revises: 0029_report_presets_created_at
"""
from alembic import op
import sqlalchemy as sa


revision = "0030_leave_type_name_zh"
down_revision = "0029_report_presets_created_at"
branch_labels = None
depends_on = None


def upgrade():
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("leave_types")}
    if "name_zh" not in columns:
        op.add_column("leave_types", sa.Column("name_zh", sa.String(100), nullable=True))


def downgrade():
    # This revision claimed a downgrade with a bare pass, so `alembic downgrade` reported success and left the
    # schema exactly as it was (reviewer3, L16). A silent no-op is worse than a refusal: it says the step back
    # happened when nothing happened. Restoring the backup taken before this migration is the supported way back.
    raise NotImplementedError(
        "Revision 0030_leave_type_name_zh has no downgrade. Restore the backup taken before this migration instead."
    )
