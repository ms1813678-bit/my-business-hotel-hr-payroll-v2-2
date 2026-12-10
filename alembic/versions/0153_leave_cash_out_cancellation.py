"""a cash-out can be reversed with a reason, never deleted

A cash-out receipt writes one ledger debit and refuses every later read that does not verify. Recording one by mistake
left the days gone and no way back: the receipt is immutable by design, and deleting it would break the ledger proof
that the other modules rely on (Main, 10 Dec 2026). The receipt now carries its own cancellation record, and the money
is put back by a counter credit with its own source key, so the ledger still adds up and the history says what happened.

Revision ID: 0153_leave_cash_out_cancelled
Revises: 0152_run_month_partial_unique
"""
import sqlalchemy as sa
from alembic import op

revision = '0153_leave_cash_out_cancelled'
down_revision = '0152_run_month_partial_unique'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('leave_cash_outs', sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('leave_cash_outs', sa.Column('cancelled_by', sa.String(length=80), nullable=True))
    op.add_column('leave_cash_outs', sa.Column('cancellation_reason', sa.Text(), nullable=True))
    op.add_column('leave_cash_outs', sa.Column('reversal_ledger_id', sa.Integer(), nullable=True))
    op.create_foreign_key('fk_leave_cash_outs_reversal_ledger', 'leave_cash_outs', 'leave_balance_transactions',
                          ['reversal_ledger_id'], ['id'], ondelete='RESTRICT')
    # The receipt stays immutable. Exactly one transition is allowed, once: writing the cancellation record on a row
    # that was not cancelled yet. Every other column must come through byte-identical, and a cancelled row never moves
    # again. The DELETE and TRUNCATE triggers from 0074 are untouched.
    op.execute('DROP TRIGGER trg_leave_cash_out_update ON leave_cash_outs')
    op.execute("""CREATE OR REPLACE FUNCTION allow_only_leave_cash_out_cancellation() RETURNS trigger AS $$
        BEGIN
            IF OLD.cancelled_at IS NOT NULL THEN
                RAISE EXCEPTION 'cash-out receipt is immutable';
            END IF;
            IF (to_jsonb(NEW) - 'cancelled_at' - 'cancelled_by' - 'cancellation_reason' - 'reversal_ledger_id')
               IS DISTINCT FROM
               (to_jsonb(OLD) - 'cancelled_at' - 'cancelled_by' - 'cancellation_reason' - 'reversal_ledger_id') THEN
                RAISE EXCEPTION 'cash-out receipt is immutable';
            END IF;
            IF NEW.cancelled_at IS NULL OR NEW.reversal_ledger_id IS NULL
               OR coalesce(btrim(NEW.cancelled_by), '') = '' OR coalesce(btrim(NEW.cancellation_reason), '') = '' THEN
                RAISE EXCEPTION 'cash-out cancellation needs an actor, a reason and the reversing ledger row';
            END IF;
            RETURN NEW;
        END; $$ LANGUAGE plpgsql""")
    op.execute('CREATE TRIGGER trg_leave_cash_out_cancel BEFORE UPDATE ON leave_cash_outs FOR EACH ROW '
               'EXECUTE FUNCTION allow_only_leave_cash_out_cancellation()')


def downgrade():
    if op.get_bind().execute(sa.text('SELECT count(*) FROM leave_cash_outs WHERE cancelled_at IS NOT NULL')).scalar_one():
        raise RuntimeError('Refusing downgrade: a reversed cash-out is evidence of a reversal.')
    op.execute('DROP TRIGGER trg_leave_cash_out_cancel ON leave_cash_outs')
    op.execute('DROP FUNCTION allow_only_leave_cash_out_cancellation()')
    op.execute('CREATE TRIGGER trg_leave_cash_out_update BEFORE UPDATE ON leave_cash_outs FOR EACH STATEMENT '
               'EXECUTE FUNCTION prevent_leave_cash_out_mutation()')
    op.drop_constraint('fk_leave_cash_outs_reversal_ledger', 'leave_cash_outs', type_='foreignkey')
    for column in ('reversal_ledger_id', 'cancellation_reason', 'cancelled_by', 'cancelled_at'):
        op.drop_column('leave_cash_outs', column)
