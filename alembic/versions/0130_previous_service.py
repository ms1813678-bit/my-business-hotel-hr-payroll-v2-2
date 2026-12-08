"""Previous service outside the hotel: whole years plus the date HR recorded them.

Main's queue item 1 (8 Dec 2026). Optional, and NULL means none recorded: no existing calculation changes for an
employee without it. It is a separate migration because a migration already applied is never edited.
"""
from alembic import op

revision = '0130_previous_service'
down_revision = '0129_review_seen_entries'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS previous_service_years INTEGER")
    op.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS previous_service_as_of DATE")
    op.execute(
        """DO $$ BEGIN
               ALTER TABLE employees ADD CONSTRAINT ck_employee_previous_service_nonnegative
               CHECK (previous_service_years IS NULL OR previous_service_years >= 0);
           EXCEPTION WHEN duplicate_object THEN NULL; END $$;"""
    )


def downgrade():
    op.execute("ALTER TABLE employees DROP CONSTRAINT IF EXISTS ck_employee_previous_service_nonnegative")
    op.execute("ALTER TABLE employees DROP COLUMN IF EXISTS previous_service_as_of")
    op.execute("ALTER TABLE employees DROP COLUMN IF EXISTS previous_service_years")
