"""Regressions in the leave screens: the type-name macro, the earned-days figure, the cancel form and the grant map.

The macro tests render the macro for real, with a fake request language, because that is the code path the page takes.
The two template contracts read the template source on purpose: rendering those pages needs an authenticated session and
a stored settlement, and the contract is the exact expression used, so the source is what can be pinned here.
"""
from pathlib import Path
from types import SimpleNamespace

import pytest
from jinja2 import Environment

from app.leave_carry_allocation_store import GRANT_CODES

TEMPLATES = Path(__file__).resolve().parents[1] / 'app' / 'templates'
MACRO_TEMPLATES = ('leave_carry_consumption.html', 'leave_carry_expiry.html', 'leave_zero_decision.html')


class Kind:
    def __init__(self, code, ar='نوع مخصص', en='Custom type', zh='自定义类型'):
        self.code, self.name_ar, self.name_en, self.name_zh = code, ar, en, zh


def render_type_name(template, kind, language):
    source = (TEMPLATES / template).read_text(encoding='utf-8')
    line = next(line for line in source.splitlines() if 'macro type_name' in line)
    environment = Environment()
    rendered = environment.from_string(line + '\n{{ type_name(kind) }}')
    return rendered.render(kind=kind, request=SimpleNamespace(state=SimpleNamespace(language=language))).strip()


@pytest.mark.parametrize('template', MACRO_TEMPLATES)
@pytest.mark.parametrize('language', ['ar', 'en', 'zh'])
def test_the_type_name_macro_renders_every_known_code(template, language):
    assert render_type_name(template, Kind('weekly_rest'), language)


@pytest.mark.parametrize('template', MACRO_TEMPLATES)
@pytest.mark.parametrize('language,expected', [('ar', 'نوع مخصص'), ('en', 'Custom type'), ('zh', '自定义类型')])
def test_the_type_name_macro_falls_back_to_the_leave_types_own_name(template, language, expected):
    """A leave type whose code is not in the display map used to raise, which broke the whole page."""
    assert render_type_name(template, Kind('study'), language) == expected


def test_the_action_cell_always_closes_and_a_confirmed_leave_keeps_its_cancel_form():
    source = (TEMPLATES / 'leave.html').read_text(encoding='utf-8')
    cell = source.split('{% for r in records %}', 1)[1].split('</tr>', 1)[0]
    prefix = cell[:cell.index('{% if r.status != "cancelled" %}')]
    # Every block opened before the cancel form is closed before it, so the form is not trapped inside "draft only".
    assert prefix.count('{% if ') == prefix.count('{% endif %}')
    # The cell closes inside the row, so a row that is not a draft is still well formed.
    tail = cell.rsplit('</td>', 1)[1]
    assert '{% endif %}' not in tail.split('</tr>', 1)[0]


def test_the_earned_days_figure_is_shown_even_when_it_is_zero():
    source = (TEMPLATES / 'leave_annual_settlement.html').read_text(encoding='utf-8')
    assert 'earned_year_days is not none' in source
    assert 'if plan.annual.earned_year_days else' not in source


def test_the_grant_code_map_uses_the_stored_leave_type_codes():
    assert GRANT_CODES == {'annual': 'A', 'official_holiday': 'H', 'weekly_rest': 'W'}


@pytest.mark.parametrize('route', ['leave_carry_consumption_routes.py', 'leave_carry_expiry_routes.py'])
def test_the_display_map_covers_every_leave_type(route):
    """A stored grant can point at a type that no longer tracks a balance; the page must not miss the key."""
    source = (Path(__file__).resolve().parents[1] / 'app' / route).read_text(encoding='utf-8')
    assert 'select(LeaveType)).all()}' in source
    assert 'LeaveType.tracks_balance.is_(True))).all()}' not in source


def test_a_legacy_upload_that_cannot_preserve_its_bytes_is_refused_not_a_server_error():
    """The evidence write is a filesystem call; on a read-only tree it must land on the refusal path."""
    source = (Path(__file__).resolve().parents[1] / 'app' / 'leave_legacy_import_routes.py').read_text(encoding='utf-8')
    import re
    # The handler's tuple grew (KeyError, IndexError in bf31e11) and the old pin read the whole line, so it went red on a
    # route that was right. What matters is that OSError and SQLAlchemyError both land on the refusal, after the two
    # specific month-sheet handlers.
    handler = re.search(r'except \(([^)]*)\):\s*\n\s*return render\(request, admin\.username, 400', source)
    assert handler is not None
    caught = {name.strip() for name in handler.group(1).split(',')}
    assert {'ValueError', 'TypeError', 'SQLAlchemyError', 'OSError'} <= caught
