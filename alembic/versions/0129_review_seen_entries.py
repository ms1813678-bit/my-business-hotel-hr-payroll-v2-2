"""The review record also carries the entries that already existed when the screen was recorded.

An approval refuses a change caused by an entry that was not in that set, which is the rule Instinct set on 8 Dec 2026
without comparing clocks. It is a separate migration because editing a migration that has already been applied leaves
every database that ran it without the column (reviewer3 LOW 2, 8 Dec 2026).
"""
from alembic import op

revision = '0129_review_seen_entries'
down_revision = '0128_review_figures'
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "ALTER TABLE payroll_review_figures ADD COLUMN IF NOT EXISTS seen_entries TEXT NOT NULL DEFAULT '[]'"
    )


def downgrade():
    op.execute("ALTER TABLE payroll_review_figures DROP COLUMN IF EXISTS seen_entries")
