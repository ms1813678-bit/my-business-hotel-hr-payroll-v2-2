"""Real concurrent PG allowance saves. Existing migrated synthetic fixture."""
from decimal import Decimal
import threading

from sqlalchemy import select, text

from app.allowance_catalog import KINDS, total
from app.models import AuditLog, PayrollItem
from app.payroll_allowances import save_allowances
from app.print_amounts import printed_pounds
from tests.test_overtime_day_concurrency import committed_day  # noqa: F401


def test_parallel_allowance_saves_atomic_last_write_not_sum(committed_day):  # noqa: F811
    factory, auth, item_id, _ = committed_day
    barrier = threading.Barrier(2)
    results = []

    def save(amount):
        try:
            with factory.begin() as db:
                barrier.wait(timeout=5)
                amounts = {k: '0.00' for k in KINDS}
                amounts['housing'] = amount
                save_allowances(db, item_id=item_id, amounts=amounts, other_note='', identity=auth)
            results.append('ok')
        except Exception as exc:
            results.append(type(exc).__name__ + ': ' + str(exc))

    workers = [threading.Thread(target=save, args=(amount,)) for amount in ('100.25', '200.50')]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(10)
    assert not any(w.is_alive() for w in workers)
    assert results == ['ok', 'ok'], results
    with factory() as db:
        item = db.get(PayrollItem, item_id)
        assert total(item) in {Decimal('100.25'), Decimal('200.50')}
        assert item.net_pay == printed_pounds(item.base_salary + total(item))
        assert len(list(db.scalars(select(AuditLog).where(AuditLog.action == 'payroll_allowances_updated')))) == 2


def test_parallel_month_freeze_waits_until_allowance_and_net_commit(committed_day):  # noqa: F811
    factory, auth, item_id, _ = committed_day
    started, done = threading.Event(), threading.Event()
    errors = []
    def freeze():
        try:
            with factory.begin() as db:
                started.set()
                db.execute(text("UPDATE payroll_runs SET status='approved' WHERE id=(SELECT payroll_run_id FROM payroll_items WHERE id=:i)"), {'i': item_id})
            done.set()
        except Exception as exc:
            errors.append(exc)
    with factory.begin() as db:
        amounts = {k: '0.00' for k in KINDS}; amounts['housing'] = '100.25'
        save_allowances(db, item_id=item_id, amounts=amounts, other_note='', identity=auth)
        worker = threading.Thread(target=freeze); worker.start()
        assert started.wait(3)
        assert not done.wait(.15)
    worker.join(8)
    assert done.is_set() and not errors
    with factory() as db:
        item = db.get(PayrollItem, item_id)
        assert total(item) == Decimal('100.25')
        assert item.net_pay == printed_pounds(item.base_salary + total(item))
