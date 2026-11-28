"""Sick counter column on the leave page (Mo option 2, 2026-11-28 19:56:42 EET). Display only, synthetic data."""
import re
from datetime import date

from app.models import Employee, LeaveBalanceTransaction, LeaveRegisterEntry, LeaveRecord
from app.leave_sick_counter_view import sick_counter_by_employee
from tests.test_leave_routes import leave_client, login  # noqa: F401


def _add_sick(client, days, certificate_for=()):
    with client.test_session_factory() as db:
        for d in days:
            db.add(LeaveRegisterEntry(employee_id=client.test_employee_id, work_date=d, code='S',
                                      certificate_attached=True if d in certificate_for else None,
                                      source='synthetic_test', recorded_by='test'))
        db.commit()


def test_counter_counts_calendar_year_only_and_flags_missing_certificates(leave_client):
    c = leave_client
    days = [date(2026, 3, n) for n in (1, 2, 3)] + [date(2025, 12, 31), date(2027, 1, 1)]
    _add_sick(c, days, certificate_for={date(2026, 3, 1)})
    with c.test_session_factory() as db:
        for n, code in ((10, 'A'), (11, 'U'), (12, 'H'), (13, 'W')):
            db.add(LeaveRegisterEntry(employee_id=c.test_employee_id, work_date=date(2026, 3, n), code=code,
                                      certificate_attached=None, source='synthetic_test', recorded_by='test'))
        db.commit()
    with c.test_session_factory() as db:
        out = sick_counter_by_employee(db, [c.test_employee_id], date(2026, 11, 17))
    assert out[c.test_employee_id] == {'days': 3, 'reached': (), 'missing_certificate': 2}


def test_thresholds_90_and_180_are_reported_and_nothing_is_written(leave_client):
    c = leave_client
    from datetime import timedelta
    first = date(2026, 1, 1)
    _add_sick(c, [first + timedelta(days=n) for n in range(95)])
    with c.test_session_factory() as db:
        before = (db.query(LeaveBalanceTransaction).count(), db.query(LeaveRecord).count(),
                  db.query(LeaveRegisterEntry).count())
        out = sick_counter_by_employee(db, [c.test_employee_id], date(2026, 11, 17))
        after = (db.query(LeaveBalanceTransaction).count(), db.query(LeaveRecord).count(),
                 db.query(LeaveRegisterEntry).count())
    assert out[c.test_employee_id]['days'] == 95 and out[c.test_employee_id]['reached'] == (90,)
    assert before == after


def test_leave_page_shows_column_alert_and_warning_in_three_languages(leave_client):
    c = leave_client
    login(c)
    _add_sick(c, [date(2026, 3, 1), date(2026, 3, 2)], certificate_for={date(2026, 3, 1)})
    ar = c.get('/leave').text
    assert 'مرضية سنة' in ar and '2026' in ar and 'تنبيه المرضي' in ar
    assert re.search(r'<td>2</td>\s*<td><span>لم يبلغ أي حد</span><br><small><span>أيام بلا شهادة طبية</span> 1</small></td>', ar)
    assert 'لم يبلغ أي حد' in ar and 'أيام بلا شهادة طبية' in ar and 'تحذير فقط، لا يُرفض أي يوم مرضي' in ar
    for lang, needles in (('en', ['Sick leave, year', 'Sick alert', 'No threshold reached',
                                   'Days without a medical certificate:', 'Warning only, no sick day is rejected']),
                          ('zh', ['病假，年份', '病假提醒', '未达到任何阈值', '无医疗证明的天数：', '仅提醒，不会拒绝任何病假日'])):
        c.get(f'/language/{lang}', headers={'referer': 'http://testserver/leave'}, follow_redirects=False)
        page = c.get('/leave').text
        for n in needles:
            assert n in page, (lang, n)
        body = re.sub(r'<(script|style).*?</\1>', '', page, flags=re.S)
        for ar_only in ('مرضية سنة', 'تنبيه المرضي', 'لم يبلغ أي حد', 'بلا شهادة طبية'):
            assert ar_only not in body, (lang, ar_only)


def test_leave_page_shows_the_reached_threshold(leave_client):
    from datetime import timedelta
    c = leave_client
    login(c)
    _add_sick(c, [date(2026, 1, 1) + timedelta(days=n) for n in range(95)], certificate_for={date(2026, 1, 1) + timedelta(days=n) for n in range(95)})
    page = c.get('/leave').text
    assert re.search(r'<td>95</td>\s*<td><span>بلغ الحد</span> 90</td>', page)
    assert 'تحذير فقط، لا يُرفض أي يوم مرضي' not in page
    for lang, needle in (('en', '<span>Threshold reached:</span> 90'), ('zh', '<span>已达到阈值：</span> 90')):
        c.get(f'/language/{lang}', headers={'referer': 'http://testserver/leave'}, follow_redirects=False)
        assert needle in c.get('/leave').text, lang
