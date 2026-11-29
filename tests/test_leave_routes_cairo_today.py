"""Leave routes must take "today" from the Cairo calendar, never the host clock.

On a UTC host the two differ from 22:00 to 24:00 UTC, so date.today() gives
yesterday's Cairo date there. The static guard below follows import aliases
(from datetime import date as d; import datetime as dt; dt.date.today()).
"""
import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / 'app'
SITES = {
    'leave_carry_grant_routes': 2,
    'leave_late_year_routes': 1,
    'leave_month_preview_routes': 1,
    'leave_termination_routes': 1,
}
CLOCK = {'today', 'now', 'utcnow', 'fromtimestamp'}
NEEDS_NO_ZONE = {'now', 'fromtimestamp'}  # a timezone argument makes them explicit


def host_clock_calls(tree):
    """Calls that read the host date or time through any alias of datetime."""
    classes, modules = set(), set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module == 'datetime':
            classes |= {a.asname or a.name for a in n.names if a.name in ('date', 'datetime')}
        elif isinstance(n, ast.Import):
            modules |= {a.asname or a.name for a in n.names if a.name == 'datetime'}
    bad = []
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in CLOCK):
            continue
        if n.func.attr in NEEDS_NO_ZONE and (n.args or n.keywords):
            continue
        base = n.func.value
        if isinstance(base, ast.Name) and base.id in classes:
            bad.append(n.lineno)
        elif (isinstance(base, ast.Attribute) and base.attr in ('date', 'datetime')
              and isinstance(base.value, ast.Name) and base.value.id in modules):
            bad.append(n.lineno)
    return bad


def test_guard_detects_aliases():
    for src in ('from datetime import date as d\nd.today()',
                'import datetime as dt\ndt.date.today()',
                'import datetime\ndatetime.datetime.now()',
                'import datetime\ndatetime.datetime.today()',
                'from datetime import datetime\ndatetime.utcnow()'):
        assert host_clock_calls(ast.parse(src)), src
    assert host_clock_calls(ast.parse('from datetime import datetime\ndatetime.now(tz)')) == []
    assert host_clock_calls(ast.parse('from datetime import date\ndate.fromisoformat("2026-01-01")')) == []


@pytest.mark.parametrize('module,sites', SITES.items())
def test_leave_route_uses_cairo_today_not_host_date(module, sites):
    tree = ast.parse((APP / f'{module}.py').read_text(encoding='utf-8'))
    assert host_clock_calls(tree) == [], f'{module} reads the host clock'
    uses = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
            and n.func.id == 'today_cairo']
    assert len(uses) == sites
    imported = [a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == 'app.open_month'
                for a in n.names]
    assert 'today_cairo' in imported


def test_no_production_module_reads_host_date():
    # The one allowed use is a backup file-name stamp in main.py, matched by its
    # text, not its line number, so unrelated edits above it do not break this.
    allowed = ('main.py', 'datetime.now().strftime("%Y%m%d-%H%M%S-%f")')
    offenders, allowed_seen = [], 0
    for path in sorted(APP.glob('*.py')):
        text = path.read_text(encoding='utf-8')
        lines = text.split('\n')
        for line in host_clock_calls(ast.parse(text)):
            if path.name == allowed[0] and allowed[1] in lines[line - 1]:
                allowed_seen += 1
            else:
                offenders.append(f'{path.name}:{line}')
    assert offenders == []
    assert allowed_seen == 1
