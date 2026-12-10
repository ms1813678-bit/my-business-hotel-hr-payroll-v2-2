"""record a refused push whatever its reason

The record's reason was limited to the four restore reasons, so a push refused for anything else wrote nothing and the
administrator's screen stayed empty while the device sat stopped (Main, 10 Dec 2026). The constraint now refuses only a
blank reason; the column's 64 characters are the only length limit. Existing rows all carry one of the four reasons, so
they satisfy the new constraint as they are.

Revision ID: 0149_sync_refused_any_reason
Revises: 0148_payroll_item_day_rates
"""
from alembic import op

revision = '0149_sync_refused_any_reason'
down_revision = '0148_payroll_item_day_rates'
branch_labels = None
depends_on = None

OLD = ("reason IN ('device_epoch_newer', 'device_counter_ahead', "
       "'device_epoch_older_decision_needed', 'epoch_mismatch')")


def upgrade():
    op.execute("ALTER TABLE sync_refused_pushes DROP CONSTRAINT IF EXISTS ck_sync_refused_pushes_reason")
    op.execute("ALTER TABLE sync_refused_pushes ADD CONSTRAINT ck_sync_refused_pushes_reason "
               "CHECK (length(btrim(reason)) > 0)")


def downgrade():
    # A row written under the wider rule cannot satisfy the old constraint, so the downgrade deletes it: the reason it
    # carries is not one the old schema can describe, and a failed downgrade on a real database is worse.
    op.execute("DELETE FROM sync_refused_pushes WHERE reason NOT IN ('device_epoch_newer', 'device_counter_ahead', "
               "'device_epoch_older_decision_needed', 'epoch_mismatch')")
    op.execute("ALTER TABLE sync_refused_pushes DROP CONSTRAINT IF EXISTS ck_sync_refused_pushes_reason")
    op.execute("ALTER TABLE sync_refused_pushes ADD CONSTRAINT ck_sync_refused_pushes_reason CHECK (%s)" % OLD)
