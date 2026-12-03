"""Item 3a option 2: read-time 'matches department file' mark. No writes, no hours, no payroll effect."""
import json
from datetime import date, datetime, UTC
from pathlib import Path

from app.attendance_match_marks import matched_day_marks, MATCHED_STATE

ROOT = Path(__file__).resolve().parents[1]
D = date(2026, 11, 3)


class FakeDb:
    def __init__(self, rows):
        self.rows = rows
        self.calls = 0

    def execute(self, _stmt):
        self.calls += 1
        rows = self.rows
        class R:
            def all(self_inner):
                return rows
        return R()


def prep(pid, days, sha='a' * 64, ts=1):
    return (pid, json.dumps({'days': days}), sha, datetime(2026, 11, 20, ts, tzinfo=UTC))


def day(emp, d, state):
    return {'employee_id': emp, 'date': d.isoformat(), 'state': state}


def test_matched_day_gets_mark_with_reference():
    db = FakeDb([prep('p1', [day(1, D, MATCHED_STATE)], sha='abcdef123456' + '0' * 52)])
    m = matched_day_marks(db, [(1, D)])
    assert m[(1, D)]['reference'] == 'abcdef123456' and m[(1, D)]['comparison_id'] == 'p1'


def test_other_states_get_no_mark():
    for state in ('presence_without_calendar_punch_needs_review', 'unreadable_fingerprint_evidence_needs_review',
                  'absence_with_calendar_punch_needs_review', 'explicit_leave_with_calendar_punch_needs_review'):
        assert matched_day_marks(FakeDb([prep('p', [day(1, D, state)])]), [(1, D)]) == {}


def test_newest_comparison_decides():
    newest_unmatched = prep('new', [day(1, D, 'unreadable_fingerprint_evidence_needs_review')])
    older_matched = prep('old', [day(1, D, MATCHED_STATE)])
    assert matched_day_marks(FakeDb([newest_unmatched, older_matched]), [(1, D)]) == {}
    assert matched_day_marks(FakeDb([prep('new', [day(1, D, MATCHED_STATE)]), prep('old', [day(1, D, 'x')])]), [(1, D)])[(1, D)]['comparison_id'] == 'new'


def test_other_employee_or_date_not_marked_and_bad_rows_skipped():
    rows = [('bad', 'not json', 'f' * 64, datetime(2026, 11, 20, tzinfo=UTC)),
            ('bad2', json.dumps({'days': 5}), 'f' * 64, datetime(2026, 11, 20, tzinfo=UTC)),
            prep('ok', [day(2, D, MATCHED_STATE), {'employee_id': 1, 'date': 'nope', 'state': MATCHED_STATE}, 'junk'])]
    assert matched_day_marks(FakeDb(rows), [(1, D)]) == {}
    assert matched_day_marks(FakeDb(rows), []) == {}


def test_module_is_read_only():
    src = (ROOT / 'app' / 'attendance_match_marks.py').read_text(encoding='utf-8')
    for word in ('db.add(', 'commit', 'flush', 'delete(', 'update(', 'insert('):
        assert word not in src


def test_template_shows_mark_only_when_present_and_keeps_approval_form():
    html = (ROOT / 'app' / 'templates' / 'attendance_review.html').read_text(encoding='utf-8')
    assert html.count('{% if record.match_mark %}') == 2
    assert 'مطابق لملف القسم' in html and 'action="/attendance/{{ record.id }}/approve"' in html


def test_en_zh_render_is_pure_with_entries_applied():
    from app import i18n
    en = {"مطابق لملف القسم": "Matches department file", "مرجع المقارنة:": "Comparison reference:"}
    zh = {"مطابق لملف القسم": "与部门文件一致", "مرجع المقارنة:": "比对编号："}
    prev_en = {k: i18n.EN.get(k) for k in en}; prev_zh = {k: i18n.ZH.get(k) for k in zh}
    i18n.EN.update(en); i18n.ZH.update(zh)
    try:
        html = '<p><span class="badge">مطابق لملف القسم</span> <span>تحتاج مراجعة الوردية والاتجاه والمصدر</span> | <span>مرجع المقارنة:</span> <bdi>abc</bdi></p>'
        for lang, want in (("en", "Matches department file"), ("zh", "与部门文件一致")):
            out = i18n.translate_html(html, lang)
            assert want in out
            body = out.split("<p>", 1)[1]
            assert not any("\u0600" <= c <= "\u06ff" for c in body)
    finally:
        for k, v in prev_en.items():
            i18n.EN.pop(k, None) if v is None else i18n.EN.__setitem__(k, v)
        for k, v in prev_zh.items():
            i18n.ZH.pop(k, None) if v is None else i18n.ZH.__setitem__(k, v)


def test_a_day_is_marked_from_a_comparison_older_than_any_fixed_number_of_newer_ones():
    """The newest-25 cap is gone: an old comparison still marks its days."""
    older = prep('old', [day(1, D, MATCHED_STATE)], sha='b' * 64, ts=1)
    newer = [prep(f'n{i}', [day(9, date(2026, 11, 4), MATCHED_STATE)], sha='c' * 64, ts=2) for i in range(40)]
    m = matched_day_marks(FakeDb([*newer, older]), [(1, D), (9, date(2026, 11, 4))])
    assert m[(1, D)]['comparison_id'] == 'old'
    assert m[(9, date(2026, 11, 4))]['comparison_id'] == 'n0'


def test_comparisons_written_before_the_requested_day_are_not_scanned():
    """A comparison of a day is always written on or after that day, so anything earlier cannot cover it."""
    before = ('early', json.dumps({'days': [day(1, D, MATCHED_STATE)]}), 'a' * 64,
              datetime(2026, 11, 1, tzinfo=UTC))
    assert matched_day_marks(FakeDb([before]), [(1, D)]) == {}
    assert matched_day_marks(FakeDb([before]), [(1, D)], since=date(2026, 11, 1))[(1, D)]['comparison_id'] == 'early'


def test_lookup_carries_no_row_limit():
    """Regression guard: the newest-N cap must not come back."""
    from sqlalchemy.dialects import postgresql
    from sqlalchemy import select
    from app import attendance_match_marks as mod
    captured = {}

    class Db:
        def execute(self, stmt):
            captured['sql'] = str(stmt.compile(dialect=postgresql.dialect()))
            class R:
                def all(self_inner):
                    return []
            return R()

    mod.matched_day_marks(Db(), [(1, D)])
    assert 'LIMIT' not in captured['sql'].upper()
    assert 'created_at >=' in captured['sql']


def test_same_day_comparison_saved_just_after_cairo_midnight_is_not_cut_off():
    # Saved 00:30 Cairo on D = 22:30 UTC on D-1: earlier than D 00:00 UTC, yet it covers D.
    from datetime import timedelta
    early = (('early'), json.dumps({'days': [day(1, D, MATCHED_STATE)]}), 'b' * 64,
             datetime(2026, 11, 2, 22, 30, tzinfo=UTC))
    m = matched_day_marks(FakeDb([early]), [(1, D)])
    assert m[(1, D)]['comparison_id'] == 'early'
    # A row older than the day before is still skipped.
    old = ('old', json.dumps({'days': [day(1, D, MATCHED_STATE)]}), 'c' * 64,
           datetime(2026, 11, 2, 0, 0, tzinfo=UTC) - timedelta(seconds=1))
    assert matched_day_marks(FakeDb([old]), [(1, D)]) == {}
