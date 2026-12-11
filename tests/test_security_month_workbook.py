"""Monthly empty Security sheet: layout, guards, and a round trip through the existing roster reader. Synthetic data."""
from datetime import date, time
from io import BytesIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Department, Employee
from app.schedule_workbook import MANIFEST_SHEET
from app.security_month_workbook import (SECURITY_SHEET, build_empty_month_workbook, check_exported_month,
                                         read_month_manifest)
from app.security_roster_import import parse_security_roster_xlsx


def _guard(db, department, code, name, status='active'):
    employee = Employee(code=code, full_name=name, department_id=department.id, position='Security Guard',
                        hire_date=date(2024, 1, 1), basic_salary=1000, daily_hours=8, status=status)
    db.add(employee)
    db.flush()
    return employee


@pytest.fixture
def ctx():
    with SessionLocal() as db:
        try:
            security = db.scalar(select(Department).where(Department.name == 'Security'))
            if security is None:
                security = Department(name='Security', name_en='Security')
                db.add(security)
                db.flush()
            guards = [_guard(db, security, 'SG10', 'Guard Ten'), _guard(db, security, 'SG9', 'Guard Nine'),
                      _guard(db, security, 'SG11', 'Guard Left', status='terminated'),
                      _guard(db, security, 'SG12', 'Guard Twelve')]
            yield db, guards
        finally:
            db.rollback()


def _sheet(payload):
    return load_workbook(BytesIO(payload))[SECURITY_SHEET]


def test_every_day_of_the_month_and_only_active_guards(ctx):
    db, _ = ctx
    ws = _sheet(build_empty_month_workbook(db, date(2026, 12, 1)))
    dates = [ws.cell(r, 2).value for r in range(6, 37)]
    assert dates[0] == '2026-12-01' and dates[-1] == '2026-12-31' and ws.cell(37, 2).value is None
    assert [ws.cell(5, c).value for c in (3, 4, 5)] == ['Guard Nine', 'Guard Ten', 'Guard Twelve'] and ws.cell(5, 6).value is None
    assert ws.cell(5, 2).value == 'التاريخ' and ws.cell(5, 1).value is None
    assert all(ws.cell(r, c).value is None for r in range(6, 37) for c in (3, 4, 5))
    feb = _sheet(build_empty_month_workbook(db, date(2027, 2, 1)))
    assert feb.cell(33, 2).value == '2027-02-28' and feb.cell(34, 2).value is None


def test_guards_protection_validation_and_manifest(ctx):
    db, guards = ctx
    payload = build_empty_month_workbook(db, date(2026, 12, 1), export_id=77)
    ws = _sheet(payload)
    assert ws.protection.sheet and ws.cell(6, 3).protection.locked is False and ws.cell(6, 2).protection.locked is True
    assert 'OFF' in ws.data_validations.dataValidation[0].formula1 and ws.data_validations.dataValidation[0].errorStyle == 'stop'
    manifest = read_month_manifest(payload)
    assert manifest.export_id == 77 and manifest.month_start == date(2026, 12, 1)
    by_code = {g.code: g.id for g in guards}
    assert manifest.employee_ids == (by_code['SG9'], by_code['SG10'], by_code['SG12'])
    wb = load_workbook(BytesIO(payload))
    wb[MANIFEST_SHEET].cell(1, 1).value = wb[MANIFEST_SHEET].cell(1, 1).value.replace('"export_id":77', '"export_id":78')
    out = BytesIO()
    wb.save(out)
    with pytest.raises(ValueError):
        read_month_manifest(out.getvalue())
    wb = load_workbook(BytesIO(payload))
    wb[SECURITY_SHEET].cell(4, 1).value = 'x'
    out = BytesIO()
    wb.save(out)
    with pytest.raises(ValueError):
        read_month_manifest(out.getvalue())


def test_refusals(ctx):
    db, _ = ctx
    with pytest.raises(ValueError):
        build_empty_month_workbook(db, date(2026, 12, 2))
    with pytest.raises(ValueError):
        build_empty_month_workbook(db, date(2026, 12, 1), export_id='x')


def test_the_filled_file_reads_back_through_the_existing_security_roster_reader(ctx):
    db, guards = ctx
    ws_wb = load_workbook(BytesIO(build_empty_month_workbook(db, date(2026, 12, 1))))
    ws = ws_wb[SECURITY_SHEET]
    for r in range(6, 37):
        ws.cell(r, 3).value = time(8, 0)
        ws.cell(r, 4).value = 'OFF' if r % 2 else time(20, 0)
        ws.cell(r, 5).value = time(16, 0)
    out = BytesIO()
    ws_wb.save(out)
    active = [g for g in guards if g.status == 'active']
    aliases = {g.full_name: g.id for g in active}
    parsed = parse_security_roster_xlsx(out.getvalue(), aliases)
    assert parsed['status'] == 'parsed_for_review' and not parsed['issues']
    assert len(parsed['records']) == 31 and parsed['records'][0]['work_date'] == date(2026, 12, 1)


def test_the_exported_month_is_read_from_the_file_and_its_dates_must_stay_inside_it(ctx):
    """A file exported from the system carries its month; a row dated outside that month is reported. A hand-made file
    has no reference and is not rejected, it only cannot be checked."""
    db, _ = ctx
    payload = build_empty_month_workbook(db, date(2026, 12, 1), export_id=555)
    december = [date(2026, 12, day) for day in (1, 15, 31)]
    assert check_exported_month(payload, december) == (date(2026, 12, 1), ())
    assert check_exported_month(payload, december + [date(2027, 1, 5)]) == (date(2026, 12, 1), (date(2027, 1, 5),))
    assert check_exported_month(payload, december + [date(2026, 11, 30)]) == (date(2026, 12, 1), (date(2026, 11, 30),))
    hand_made = BytesIO()
    book = load_workbook(BytesIO(payload))
    del book[MANIFEST_SHEET]
    book.save(hand_made)
    assert check_exported_month(hand_made.getvalue(), december + [date(2027, 1, 5)]) == (None, ())


def test_the_reader_dates_every_row_from_the_date_cell_not_the_day_name(ctx):
    """The weekday column is printed in the exporting UI's language and is never used for a calculation: the reader dates
    each row from its date cell, and a day-name header in that column is not taken for an employee."""
    db, guards = ctx
    for language in ("ar", "en", "zh"):
        book = load_workbook(BytesIO(build_empty_month_workbook(db, date(2026, 12, 1), language=language)))
        ws = book[book.sheetnames[0]]
        ws.cell(5, 1).value = {"ar": "اليوم", "en": "Day", "zh": "星期"}[language]
        for r in range(6, 37):
            ws.cell(r, 3).value = time(8, 0)
            ws.cell(r, 4).value = time(20, 0)
            ws.cell(r, 5).value = time(16, 0)
        ws.cell(6, 1).value = "not-a-day-name"  # a wrong day name changes nothing: the date cell decides
        out = BytesIO()
        book.save(out)
        aliases = {g.full_name: g.id for g in guards if g.status == 'active'}
        parsed = parse_security_roster_xlsx(out.getvalue(), aliases)
        assert parsed['status'] == 'parsed_for_review' and not parsed['issues'], language
        assert len(parsed['records']) == 31 and parsed['records'][0]['work_date'] == date(2026, 12, 1)


@pytest.mark.parametrize("language,sheet,date_header,month_word,popup_title,first_weekdays", [
    ("ar", "جدول الأمن", "التاريخ", "الشهر", "قيمة غير صحيحة", ("الثلاثاء", "الأربعاء", "الخميس")),
    ("en", "Security Roster", "Date", "Month", "Invalid value", ("Tuesday", "Wednesday", "Thursday")),
    ("zh", "安保排班", "日期", "月份", "值无效", ("星期二", "星期三", "星期四"))])
def test_full_cycle_export_in_each_language_then_upload(ctx, language, sheet, date_header, month_word, popup_title,
                                                        first_weekdays):
    """Export in a UI language, fill, and read it back through the existing security roster reader. All printed text is
    in that language, the manifest still reads, and the columns and values are read correctly."""
    db, guards = ctx
    payload = build_empty_month_workbook(db, date(2026, 12, 1), export_id=4242, language=language)
    book = load_workbook(BytesIO(payload))
    assert book.sheetnames[0] == sheet
    ws = book[sheet]
    assert ws.cell(5, 2).value == date_header and ws.cell(2, 1).value.startswith(month_word)
    # The day column prints the weekday in the sheet's own language; December 2026 starts on a Tuesday.
    assert tuple(ws.cell(r, 1).value for r in (6, 7, 8)) == first_weekdays
    assert ws.cell(37, 1).value is None
    assert ws.data_validations.dataValidation[0].errorTitle == popup_title
    assert "4242" in ws.cell(4, 1).value and "08:00" in ws.cell(3, 1).value and "OFF" in ws.cell(3, 1).value
    arabic = lambda t: any("\u0600" <= c <= "\u06FF" for c in str(t))
    printed = [ws.cell(r, 1).value for r in (2, 3, 4)] + [ws.cell(5, 2).value, ws.data_validations.dataValidation[0].error]
    printed += [ws.cell(r, 1).value for r in range(6, 37)]
    assert all(arabic(t) for t in printed) == (language == "ar") and (language == "ar" or not any(arabic(t) for t in printed))
    assert read_month_manifest(payload).export_id == 4242
    for r in range(6, 37):
        ws.cell(r, 3).value = time(8, 0)
        ws.cell(r, 4).value = 'OFF' if r % 2 else time(20, 0)
        ws.cell(r, 5).value = time(16, 0)
    out = BytesIO()
    book.save(out)
    aliases = {g.full_name: g.id for g in guards if g.status == 'active'}
    parsed = parse_security_roster_xlsx(out.getvalue(), aliases)
    assert parsed['status'] == 'parsed_for_review' and not parsed['issues']
    assert len(parsed['records']) == 31 and parsed['records'][0]['work_date'] == date(2026, 12, 1)


def test_the_month_sheet_is_built_on_the_department_payroll_counts_on():
    """A database with «الأمن» (id 2) and Security (id 3), with 3 recorded as the security department.

    The sheet used to take the first active department whose name matched, which is «الأمن», while the roster, the
    coverage check, the adapters and payroll all resolved the recorded id 3. The security month sheet is the one the
    guards fill in, so it has to be the department the payroll counts on (reviewer, 11 Dec 2026).
    """
    from app.models import Base, Department, Employee, SystemSetting
    from app.security_department import SETTING_KEY
    from app.security_month_workbook import _security_department
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, expire_on_commit=False)() as db:
        arabic = Department(name="الأمن", active=True)
        english = Department(name="Security", active=True)
        db.add_all([arabic, english])
        db.flush()
        db.add(SystemSetting(key=SETTING_KEY, value=str(english.id), updated_by="test"))
        db.flush()
        assert arabic.id < english.id
        assert _security_department(db).id == english.id
    Base.metadata.drop_all(engine)
    engine.dispose()
