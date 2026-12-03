"""Sick counter column on the leave page (Mo option 2, 2026-11-28 19:56:42 EET). Display only, synthetic data."""
import re
from datetime import date

from app.models import Employee, LeaveBalanceTransaction, LeaveRegisterEntry, LeaveRecord
from app.leave_sick_counter_view import sick_counter_by_employee
from tests.test_leave_routes import leave_client, login  # noqa: F401


def _add_sick(client, days, certificate_for=(), missing_for=()):
    with client.test_session_factory() as db:
        for d in days:
            db.add(LeaveRegisterEntry(employee_id=client.test_employee_id, work_date=d, code='S',
                                      certificate_attached=(True if d in certificate_for
                                                            else False if d in missing_for else None),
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
    # Decision 21: a day with no recorded certificate flag is unknown, not missing.
    assert out[c.test_employee_id] == {'days': 3, 'reached': (), 'missing_certificate': 0,
                                       'unknown_certificate': 2, 'program_only_days': ()}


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
    _add_sick(c, [date(2026, 3, 1), date(2026, 3, 2), date(2026, 3, 3)],
              certificate_for={date(2026, 3, 1)}, missing_for={date(2026, 3, 3)})
    ar = c.get('/leave').text
    assert 'مرضية سنة' in ar and '2026' in ar and 'تنبيه المرضي' in ar
    assert re.search(r'<td>3</td>\s*<td><span>لم يبلغ أي حد</span></td>\s*<td><small><span>أيام بلا شهادة طبية</span> 1</small><br>'
                     r'<small><span>غير معروف \(لم تُسجَّل حالة الشهادة\)</span> 1</small></td>', ar)
    assert 'لم يبلغ أي حد' in ar and 'أيام بلا شهادة طبية' in ar and 'تحذير فقط، لا يُرفض أي يوم مرضي' in ar
    for lang, needles in (('en', ['Sick leave, year', 'Sick alert', 'No threshold reached',
                                   'Days without a medical certificate:', 'Warning only, no sick day is rejected',
                                   'Unknown (certificate status not recorded)']),
                          ('zh', ['病假，年份', '病假提醒', '未达到任何阈值', '无医疗证明的天数：', '仅提醒，不会拒绝任何病假日',
                                  '未知（未记录证明状态）'])):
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


def _sick_record(client, start, end, status='confirmed', certificate=None, code='sick'):
    from app.models import LeaveType
    with client.test_session_factory() as db:
        kind = db.query(LeaveType).filter(LeaveType.code == code).one()
        db.add(LeaveRecord(employee_id=client.test_employee_id, leave_type_id=kind.id, start_date=start, end_date=end,
                           calendar_days=(end - start).days + 1, charged_days=(end - start).days + 1,
                           reason='synthetic', certificate_attached=certificate, status=status, created_by='test'))
        db.commit()


def _counter(client):
    with client.test_session_factory() as db:
        return sick_counter_by_employee(db, [client.test_employee_id], date(2026, 11, 17))[client.test_employee_id]


def test_d8_sums_register_and_program_days_deduped_by_date_and_flags_program_only(leave_client):
    c = leave_client
    _add_sick(c, [date(2026, 3, n) for n in (1, 2, 3)], certificate_for={date(2026, 3, 1), date(2026, 3, 2), date(2026, 3, 3)})
    _sick_record(c, date(2026, 3, 3), date(2026, 3, 5), certificate=True)   # 3 Mar is in both sources
    out = _counter(c)
    assert out['days'] == 5                                   # 1,2,3 from the register + 4,5 from the program
    assert out['program_only_days'] == ('2026-03-04', '2026-03-05')
    assert out['missing_certificate'] == 0


def test_d8_program_days_in_the_register_as_another_code_are_still_program_only(leave_client):
    c = leave_client
    with c.test_session_factory() as db:
        db.add(LeaveRegisterEntry(employee_id=c.test_employee_id, work_date=date(2026, 3, 1), code='A',
                                  certificate_attached=None, source='synthetic_test', recorded_by='test'))
        db.commit()
    _sick_record(c, date(2026, 3, 1), date(2026, 3, 1))
    out = _counter(c)
    assert out['days'] == 1 and out['program_only_days'] == ('2026-03-01',)


def test_d8_only_confirmed_sick_records_of_this_calendar_year_count(leave_client):
    c = leave_client
    _sick_record(c, date(2026, 5, 1), date(2026, 5, 2), status='draft')
    _sick_record(c, date(2026, 5, 3), date(2026, 5, 4), status='cancelled')
    _sick_record(c, date(2026, 5, 5), date(2026, 5, 6), code='casual')
    assert _counter(c)['days'] == 0
    _sick_record(c, date(2025, 12, 30), date(2026, 1, 2))      # clipped to 1 and 2 January 2026
    _sick_record(c, date(2026, 12, 31), date(2027, 1, 3))      # clipped to 31 December 2026
    out = _counter(c)
    assert out['days'] == 3
    assert out['program_only_days'] == ('2026-01-01', '2026-01-02', '2026-12-31')


def test_d8_thresholds_use_both_sources_and_certificate_flag_falls_back_to_the_record(leave_client):
    from datetime import timedelta
    c = leave_client
    _add_sick(c, [date(2026, 1, 1) + timedelta(days=n) for n in range(60)], certificate_for={date(2026, 1, 1) + timedelta(days=n) for n in range(60)})
    _sick_record(c, date(2026, 6, 1), date(2026, 7, 10), certificate=True)   # 40 more days
    out = _counter(c)
    assert out['days'] == 100 and out['reached'] == (90,) and out['missing_certificate'] == 0
    _sick_record(c, date(2026, 8, 1), date(2026, 8, 2), certificate=False)
    assert _counter(c)['missing_certificate'] == 2


def test_d8_page_flags_program_only_days_in_three_languages_and_writes_nothing(leave_client):
    c = leave_client
    login(c)
    _add_sick(c, [date(2026, 3, 1)], certificate_for={date(2026, 3, 1)})
    _sick_record(c, date(2026, 3, 1), date(2026, 3, 2), certificate=True)
    with c.test_session_factory() as db:
        before = (db.query(LeaveBalanceTransaction).count(), db.query(LeaveRecord).count(), db.query(LeaveRegisterEntry).count())
    ar = c.get('/leave').text
    assert re.search(r'<td>2</td>\s*<td><span>لم يبلغ أي حد</span><br><small class="badge badge-warning"><span>أيام مدخلة في البرنامج ولم تُسجل بعد في إكسل الحضور</span> 1: <bdi>2026-03-02</bdi></small></td>', ar)
    for lang, needle in (('en', 'Days entered in the program but not yet recorded in the attendance Excel'),
                         ('zh', '已在程序中录入但尚未记入考勤 Excel 的天数')):
        c.get(f'/language/{lang}', headers={'referer': 'http://testserver/leave'}, follow_redirects=False)
        page = c.get('/leave').text
        assert needle in page, lang
        assert 'أيام مدخلة في البرنامج' not in re.sub(r'<(script|style).*?</\1>', '', page, flags=re.S)
    with c.test_session_factory() as db:
        assert before == (db.query(LeaveBalanceTransaction).count(), db.query(LeaveRecord).count(), db.query(LeaveRegisterEntry).count())
    c.get('/language/ar', headers={'referer': 'http://testserver/leave'}, follow_redirects=False)
    # No warning when every program day is already in the register.
    _add_sick(c, [date(2026, 3, 2)], certificate_for={date(2026, 3, 2)})
    assert 'أيام مدخلة في البرنامج' not in c.get('/leave').text


def test_d8_another_employees_records_and_register_do_not_enter_this_counter(leave_client):
    from decimal import Decimal
    from app.models import Employee, LeaveType
    c = leave_client
    with c.test_session_factory() as db:
        first = db.get(Employee, c.test_employee_id)
        other = Employee(code='MY-TEST-0002', full_name='Synthetic Other', department_id=first.department_id,
                         position='Test Position', hire_date=first.hire_date, status='active',
                         basic_salary=Decimal('5000.00'), daily_hours=Decimal('8'))
        db.add(other); db.flush()
        kind = db.query(LeaveType).filter(LeaveType.code == 'sick').one()
        db.add(LeaveRecord(employee_id=other.id, leave_type_id=kind.id, start_date=date(2026, 4, 1),
                           end_date=date(2026, 4, 3), calendar_days=3, charged_days=3, reason='synthetic',
                           certificate_attached=True, status='confirmed', created_by='test'))
        db.add(LeaveRegisterEntry(employee_id=other.id, work_date=date(2026, 4, 9), code='S',
                                  certificate_attached=True, source='synthetic_test', recorded_by='test'))
        other_id = other.id
        db.commit()
    _sick_record(c, date(2026, 3, 1), date(2026, 3, 1), certificate=True)
    with c.test_session_factory() as db:
        out = sick_counter_by_employee(db, [c.test_employee_id, other_id], date(2026, 11, 17))
    assert out[c.test_employee_id]['days'] == 1 and out[c.test_employee_id]['program_only_days'] == ('2026-03-01',)
    with c.test_session_factory() as db:   # asking for one employee only: the other's rows must not leak in
        alone = sick_counter_by_employee(db, [c.test_employee_id], date(2026, 11, 17))
    assert set(alone) == {c.test_employee_id} and alone[c.test_employee_id]['days'] == 1
    assert out[other_id]['days'] == 4 and out[other_id]['program_only_days'] == ('2026-04-01', '2026-04-02', '2026-04-03')


def test_d8_register_certificate_false_wins_over_the_record_certificate_true(leave_client):
    c = leave_client
    with c.test_session_factory() as db:
        db.add(LeaveRegisterEntry(employee_id=c.test_employee_id, work_date=date(2026, 3, 1), code='S',
                                  certificate_attached=False, source='synthetic_test', recorded_by='test'))
        db.commit()
    _sick_record(c, date(2026, 3, 1), date(2026, 3, 1), certificate=True)
    out = _counter(c)
    assert out['days'] == 1 and out['missing_certificate'] == 1 and out['program_only_days'] == ()


def test_decision_21_unknown_certificate_has_its_own_column_and_is_not_counted_as_missing(leave_client):
    c = leave_client
    login(c)
    # One day with a certificate, one explicitly without, one with no status recorded at all.
    _add_sick(c, [date(2026, 3, 1), date(2026, 3, 2), date(2026, 3, 3)],
              certificate_for={date(2026, 3, 1)}, missing_for={date(2026, 3, 2)})
    out = _counter(c)
    assert out['days'] == 3 and out['missing_certificate'] == 1 and out['unknown_certificate'] == 1
    ar = c.get('/leave').text
    assert re.search(r'<th><span>الشهادة</span></th>', ar)
    assert re.search(r'<td><small><span>أيام بلا شهادة طبية</span> 1</small><br>'
                     r'<small><span>غير معروف \(لم تُسجَّل حالة الشهادة\)</span> 1</small></td>', ar)
    # The year total line counts only explicit "no certificate", so the unknown day is not added to it.
    assert re.search(r'أيام مرضية بلا شهادة طبية هذه السنة:</span> 1\b', ar)
    for lang, needles in (('en', ['<span>Certificate</span>', 'Unknown (certificate status not recorded)']),
                          ('zh', ['<span>证明</span>', '未知（未记录证明状态）'])):
        c.get(f'/language/{lang}', headers={'referer': 'http://testserver/leave'}, follow_redirects=False)
        page = c.get('/leave').text
        for n in needles:
            assert n in page, (lang, n)
        assert 'غير معروف (لم تُسجَّل حالة الشهادة)' not in re.sub(r'<(script|style).*?</\1>', '', page, flags=re.S), lang
    c.get('/language/ar', headers={'referer': 'http://testserver/leave'}, follow_redirects=False)


def test_decision_21_a_fully_recorded_year_shows_no_unknown_and_a_dash(leave_client):
    c = leave_client
    login(c)
    _add_sick(c, [date(2026, 3, 1)], certificate_for={date(2026, 3, 1)})
    out = _counter(c)
    assert out['missing_certificate'] == 0 and out['unknown_certificate'] == 0
    ar = c.get('/leave').text
    assert re.search(r'<td><span>لم يبلغ أي حد</span></td>\s*<td>—</td>', ar)
    assert 'غير معروف (لم تُسجَّل حالة الشهادة)' not in ar
