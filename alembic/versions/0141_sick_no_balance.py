"""Sick leave does not carry a balance: the system already counts sick days on its own rolling window.

The seed in 0016 gave sick leave `tracks_balance = True`, so the screen showed a sick balance beside the sick counter
and the two numbers could disagree. The split rule follows `tracks_balance`, so a sick request crossing the year
boundary would also have been split across two years, which is wrong for days of illness counted on a rolling window
(Main, 9 Dec 2026).

The seed only runs when the table is new, so a real installation keeps the old value unless this migration changes it.
Any sick ledger rows a development database already holds are left exactly as they are and named in the audit log:
reversing them silently would be an accounting change nobody asked for. A database that holds no sick ledger row gets
no audit row: on a fresh install nothing changed for the owner to account for.
"""
import sqlalchemy as sa
from alembic import op

revision = '0141_sick_no_balance'
down_revision = '0140_leave_use_earning_year'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    held = bind.execute(sa.text(
        "SELECT count(*), coalesce(sum(days_delta), 0) FROM leave_balance_transactions l "
        "JOIN leave_types t ON t.id = l.leave_type_id WHERE t.code = 'sick'"
    )).one()
    rows, days = int(held[0]), held[1]
    bind.execute(sa.text("UPDATE leave_types SET tracks_balance = false WHERE code = 'sick'"))
    if not rows:
        # A fresh database has nothing that changed and nothing to account for: the seed simply arrives in its final
        # shape, so no audit row is written (Mo, 27 Nov 2026: a fresh database holds no data row).
        return
    bind.execute(sa.text(
        "INSERT INTO audit_logs (actor, action, entity_type, entity_id, old_value, new_value, reason, created_at) "
        "VALUES (:actor, :action, :entity_type, :entity_id, :old_value, :new_value, :reason, now())"
    ), {
        "actor": "system_admin",
        "action": "leave_type_sick_balance_removed",
        "entity_type": "leave_type",
        "entity_id": "sick",
        "old_value": "tracks_balance=true",
        "new_value": "tracks_balance=false",
        "reason": (f"Sick leave is counted on its own rolling window, not on a balance. Existing sick ledger rows were "
                   f"left untouched: {rows} row(s), {days} day(s) in total."),
    })


def downgrade():
    # A real step back, not a refusal: refusing made every downgrade below 0141 impossible on a migrated database
    # (review, 9 Dec 2026). This restores the type to the shape 0016 seeded. It does not put back any sick ledger row
    # the upgrade did not touch, because the upgrade never removed one.
    op.get_bind().execute(sa.text("UPDATE leave_types SET tracks_balance = true WHERE code = 'sick'"))
