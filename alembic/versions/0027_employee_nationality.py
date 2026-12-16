"""add employee nationality and passport

Revision ID: 0027_employee_nationality
Revises: 0026_ai_conversation_messages
"""
from alembic import op
import sqlalchemy as sa


revision = "0027_employee_nationality"
down_revision = "0026_ai_conversation_messages"
branch_labels = None
depends_on = None


def _inspector():
    return sa.inspect(op.get_bind())


def upgrade():
    existing_columns = {column["name"] for column in _inspector().get_columns("employees")}
    if "nationality" not in existing_columns:
        # No backfill: the column starts empty and empty means "not recorded". The migration used to write 'egyptian'
        # into every existing row, so the record claimed a nationality nobody entered (review, 16 Dec 2026). The reads
        # that need an answer for payroll and for the ID proof already treat an empty value as Egyptian; the record
        # itself stays honest, and the report prints "غير مسجل" until someone fills it in.
        op.add_column("employees", sa.Column("nationality", sa.String(10), nullable=True))
    if "passport_number" not in existing_columns:
        op.add_column("employees", sa.Column("passport_number", sa.String(20), nullable=True))
    existing_uniques = {item["name"] for item in _inspector().get_unique_constraints("employees")}
    if "uq_employees_passport_number" not in existing_uniques:
        op.create_unique_constraint("uq_employees_passport_number", "employees", ["passport_number"])


def downgrade():
    # This revision claimed a downgrade with a bare pass, so `alembic downgrade` reported success and left the
    # schema exactly as it was (reviewer3, L16). A silent no-op is worse than a refusal: it says the step back
    # happened when nothing happened. Restoring the backup taken before this migration is the supported way back.
    raise NotImplementedError(
        "Revision 0027_employee_nationality has no downgrade. Restore the backup taken before this migration instead."
    )
