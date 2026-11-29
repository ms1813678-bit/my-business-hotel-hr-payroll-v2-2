"""Seeded random property tests (hypothesis is not installed) and the purity check."""
import ast
import pathlib
import random
from decimal import Decimal
from fractions import Fraction

from app.clearance_dues import ADD, DEDUCT, ClearanceLeaveLine
from app.clearance_net_dues import debt_remaining, net_dues, salary_due_line

ROOT = pathlib.Path(__file__).resolve().parent.parent
ALLOWED = {'__future__', 'dataclasses', 'decimal', 'fractions', 'app.clearance_dues'}


def D(x):
    return Decimal(x)


def _cents(rng, hi):
    return D(f'{rng.randrange(0, hi * 100 + 1) / 100:.2f}')


def _leave(amount):
    return ClearanceLeaveLine(DEDUCT if amount < 0 else ADD, Fraction(0), amount, 'x')


def test_clearance_modules_import_nothing_outside_pure_stdlib():
    for name in ('clearance_dues', 'clearance_net_dues'):
        tree = ast.parse((ROOT / 'app' / f'{name}.py').read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            mods = [node.module] if isinstance(node, ast.ImportFrom) else (
                [a.name for a in node.names] if isinstance(node, ast.Import) else [])
            for m in mods:
                assert m in ALLOWED, (name, m)


def test_random_net_invariants():
    rng = random.Random(29112026)
    for _ in range(3000):
        basic, dim = _cents(rng, 20000), rng.choice([28, 29, 30, 31])
        worked = rng.randrange(0, dim + 1)
        leave_amt = _cents(rng, 3000) * rng.choice([1, -1])
        adv = _cents(rng, 15000)
        s = salary_due_line(basic_salary=basic, days_in_month=dim, days_worked=worked)
        assert abs(Fraction(s.amount) - Fraction(basic) / dim * worked) <= Fraction(1, 200)
        assert s.amount <= basic + D('0.01')
        n = net_dues(s, _leave(leave_amt), adv)
        assert n.net == s.amount + leave_amt - adv
        assert n.payable_to_employee * n.debt_owed_by_employee == 0
        assert n.net == n.payable_to_employee - n.debt_owed_by_employee
        assert n.settlement_open == (n.net < 0)
        assert n.payable_to_employee >= 0 and n.debt_owed_by_employee >= 0


def test_random_payments_never_go_negative_and_close_exactly():
    rng = random.Random(7)
    for _ in range(2000):
        debt = _cents(rng, 10000) + D('0.01')
        remaining, paid = debt, []
        while remaining > 0:
            pay = min(remaining, _cents(rng, 4000) + D('0.01'))
            paid.append(pay)
            remaining, is_open = debt_remaining(debt, paid)
            assert remaining >= 0 and is_open == (remaining > 0)
        assert sum(paid) == debt
