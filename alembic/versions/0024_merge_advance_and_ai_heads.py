"""Merge advance installment path and AI approval path into a single head.

Revision ID: 0024_merge_advance_and_ai_heads
Revises: 0023_overtime_approval, 0021_ai_command_approval
Create Date: 2026-11-17

This is an empty merge revision. Both parent heads already create the
required schema (advance installments + AI approval tables). No further
DDL is applied here.
"""
from alembic import op


# revision identifiers, used by Alembic.
revision = "0024_merge_advance_and_ai_heads"
down_revision = ("0023_overtime_approval", "0021_ai_command_approval")
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Schema already applied by the two parent heads.
    # Intentionally empty to avoid re-creating tables or constraints.
    pass


def downgrade() -> None:
    # This revision claimed a downgrade with a bare pass, so `alembic downgrade` reported success and left the
    # schema exactly as it was (reviewer3, L16). A silent no-op is worse than a refusal: it says the step back
    # happened when nothing happened. Restoring the backup taken before this migration is the supported way back.
    raise NotImplementedError(
        "Revision 0024_merge_advance_and_ai_heads has no downgrade. Restore the backup taken before this migration instead."
    )
