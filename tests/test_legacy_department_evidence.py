from calendar import monthrange
from datetime import date
from hashlib import sha256
from io import BytesIO

import pytest
from openpyxl import Workbook
from zipfile import ZipFile

from app.legacy_department_evidence import MONTHS, parse_legacy_department


def sample():
    wb = Workbook(); ws = wb.active; ws.title = 'Employee_List'
    ws.append(['Synthetic']); ws.append(['ID', 'Name', 'Hiring Date', 'End Work'])
    ws.append([1, 'Synthetic employee', date(2026, 1, 2), '30/6/2026'])
    for month, name in enumerate(MONTHS, 1):
        ws = wb.create_sheet(name); ws.append([f'ATTENDANCE {name} 2026'])
        ws.append(['ID', 'Name', *range(1, monthrange(2026, month)[1]+1)])
        ws.append([1, 'Synthetic employee', 'w', None, 'u'])
        ws.append(['TOTAL'])
    out = BytesIO(); wb.save(out); wb.close(); return out.getvalue()


def test_original_bytes_coordinates_blanks_and_codes_retained():
    payload = sample(); result = parse_legacy_department(payload, source_identity='synthetic:message', year=2026)
    assert result.original_bytes == payload and result.source_sha256 == sha256(payload).hexdigest()
    assert result.employees[0]['end_work_date'] == date(2026, 6, 30)
    assert result.days[0]['raw_value'] == 'w' and result.days[0]['code'] == 'W'
    assert result.days[0]['cell'] == 'C3'
    assert result.days[1]['code'] is None and result.days[1]['raw_value'] is None
    assert any(issue['code'] == 'day_code_outside_service' for issue in result.issues)
    assert len(result.days) == 365


def _sample_without_any_day_code():
    """The same twelve month sheets with the employee present and every day cell left empty."""
    wb = Workbook(); ws = wb.active; ws.title = 'Employee_List'
    ws.append(['Synthetic']); ws.append(['ID', 'Name', 'Hiring Date', 'End Work'])
    ws.append([1, 'Synthetic employee', date(2026, 1, 2), None])
    for month, name in enumerate(MONTHS, 1):
        ws = wb.create_sheet(name); ws.append([f'ATTENDANCE {name} 2026'])
        ws.append(['ID', 'Name', *range(1, monthrange(2026, month)[1]+1)])
        ws.append([1, 'Synthetic employee'])
        ws.append(['TOTAL'])
    out = BytesIO(); wb.save(out); wb.close(); return out.getvalue()


def test_a_twelve_month_file_with_no_day_code_anywhere_is_refused():
    """Independent reviewer through Main, 9 Dec 2026: twelve month sheets, the employee present, every day cell empty
    was accepted - 1,095 day cells, zero codes, zero issues - because the refusal only covered sheets empty of rows."""
    with pytest.raises(ValueError, match='No day codes were read'):
        parse_legacy_department(_sample_without_any_day_code(), source_identity='synthetic:blank', year=2026)


def test_corrupt_container_refuses():
    with pytest.raises(ValueError): parse_legacy_department(b'badzip', source_identity='synthetic', year=2026)


def _without_dimension(payload):
    """The same workbook with the <dimension> element removed from every sheet.

    Plenty of tools write an xlsx without it, and Excel opens those files normally.
    """
    import re
    from zipfile import ZIP_DEFLATED, ZipFile
    source = ZipFile(BytesIO(payload))
    out = BytesIO()
    with ZipFile(out, 'w', ZIP_DEFLATED) as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename.startswith('xl/worksheets/') and item.filename.endswith('.xml'):
                data = re.sub(rb'<dimension[^>]*/>', b'', data)
            target.writestr(item, data)
    return out.getvalue()


def test_a_workbook_without_a_dimension_element_still_imports():
    """LEGACY-1 (reviewer, 9 Dec 2026): with no <dimension>, openpyxl reports max_row None in read_only mode and the
    import bound compared None with 2000, so a sound file failed to import with a generic error."""
    from zipfile import ZipFile
    payload = _without_dimension(sample())
    assert b'<dimension' not in ZipFile(BytesIO(payload)).read('xl/worksheets/sheet1.xml')
    result = parse_legacy_department(payload, source_identity='synthetic:no-dimension', year=2026)
    assert result.employees[0]['source_name'] == 'Synthetic employee'
    assert len(result.days) == 365


def _employee_list_with_rows(count):
    """The sample workbook whose Employee_List carries `count` employee rows, everything else as in the sample."""
    wb = Workbook(); ws = wb.active; ws.title = 'Employee_List'
    ws.append(['Synthetic']); ws.append(['ID', 'Name', 'Hiring Date', 'End Work'])
    for row in range(1, count + 1):
        ws.append([row, f'Synthetic employee {row}', date(2026, 1, 2), None])
    for month, name in enumerate(MONTHS, 1):
        ws = wb.create_sheet(name); ws.append([f'ATTENDANCE {name} 2026'])
        ws.append(['ID', 'Name', *range(1, monthrange(2026, month)[1] + 1)])
        ws.append([1, 'Synthetic employee 1', 'w'])
        ws.append(['TOTAL'])
    out = BytesIO(); wb.save(out); wb.close(); return out.getvalue()


def test_an_employee_list_over_the_row_cap_is_refused_with_the_file_and_year_message():
    """The cap is 2,000 rows. It is enforced on what the sheet holds, so it holds with and without a <dimension>
    element, and the refusal is the message the screen shows (route, 9 Dec 2026)."""
    over = _employee_list_with_rows(2001)
    for payload in (over, _without_dimension(over)):
        with pytest.raises(ValueError, match='dimensions exceed bound'):
            parse_legacy_department(payload, source_identity='synthetic:too-many-rows', year=2026)
    # The cap counts sheet rows, so the title row and the header row come out of the 2,000: 1,998 employees is the
    # largest Employee_List the cap allows, and it imports, so the cap is a cap and not a refusal of a big file.
    at_cap = parse_legacy_department(_employee_list_with_rows(1998), source_identity='synthetic:at-cap', year=2026)
    assert len(at_cap.employees) == 1998


def test_the_dimension_refusal_reads_the_same_in_arabic_english_and_chinese():
    """What the screen says for a file the parser refuses, in each language, spelled out. The route turns the parser's
    ValueError into this one sentence and the page translates it, so this is the text a user reads."""
    from app.i18n import translate_text
    sentence = 'تعذرت قراءة ملف السجل القديم. راجع الملف والسنة.'
    assert translate_text(sentence, 'ar') == sentence
    assert translate_text(sentence, 'en') == 'The old leave record file could not be read. Check the file and the year.'
    assert translate_text(sentence, 'zh') == '无法读取旧的休假记录文件。请检查文件和年份。'
    assert translate_text('حجم الملف يتجاوز الحد.', 'en') == 'The file size exceeds the bound.'
    assert translate_text('حجم الملف يتجاوز الحد.', 'zh') == '文件大小超过限制。'


def test_the_same_workbook_with_and_without_a_dimension_gives_the_same_result():
    """LEGACY-1's own proof: not the first name and a day count, the whole parse. Employees, days and issues are
    compared as they are, so a difference anywhere in the file shows up here."""
    payload = sample()
    stripped = _without_dimension(payload)
    assert b'<dimension' not in ZipFile(BytesIO(stripped)).read('xl/worksheets/sheet1.xml')
    with_it = parse_legacy_department(payload, source_identity='synthetic:same', year=2026)
    without = parse_legacy_department(stripped, source_identity='synthetic:same', year=2026)
    assert without.employees == with_it.employees
    assert without.days == with_it.days
    assert without.issues == with_it.issues
    assert len(with_it.days) == 365 and len(with_it.issues) > 0


def test_a_real_sized_month_sheet_parses_in_seconds():
    """LEGACY-2 (reviewer, 9 Dec 2026): every ws.cell() call on a read_only sheet walks it from the first row, so a
    1,000-row month sheet cost 107 seconds. The parser now reads each sheet in one pass."""
    import time
    wb = Workbook(); ws = wb.active; ws.title = 'Employee_List'
    ws.append(['Synthetic']); ws.append(['ID', 'Name', 'Hiring Date', 'End Work'])
    ws.append([1, 'Synthetic employee', date(2026, 1, 2), None])
    for month, name in enumerate(MONTHS, 1):
        ws = wb.create_sheet(name); ws.append([f'ATTENDANCE {name} 2026'])
        days = monthrange(2026, month)[1]
        ws.append(['ID', 'Name', *range(1, days + 1)])
        for row in range(400):
            ws.append([row + 2, f'Synthetic {row}', *(['P'] * days)])
    out = BytesIO(); wb.save(out); wb.close()
    started = time.monotonic()
    result = parse_legacy_department(out.getvalue(), source_identity='synthetic:large', year=2026)
    elapsed = time.monotonic() - started
    assert len(result.days) == 400 * 365, len(result.days)
    assert elapsed < 10, elapsed


def _without_end_work_column(payload):
    """The same workbook with the optional End Work column removed from Employee_List."""
    from openpyxl import load_workbook

    workbook = load_workbook(BytesIO(payload))
    sheet = workbook['Employee_List']
    sheet.delete_cols(4)
    out = BytesIO()
    workbook.save(out)
    workbook.close()
    return out.getvalue()


def test_an_employee_list_without_an_end_work_column_still_imports():
    """The End Work column is optional. A regression in the single-pass rewrite read it unconditionally and raised
    KeyError on every file that leaves it out, which the route did not catch (reviewer, 9 Dec 2026)."""
    payload = _without_end_work_column(sample())
    result = parse_legacy_department(payload, source_identity='synthetic:no-end-work', year=2026)
    assert len(result.employees) == 1
    assert result.employees[0]['end_work_date'] is None
    assert len(result.days) == 365


def test_an_employee_list_with_only_a_header_is_refused_with_a_message():
    """An empty Employee_List raised IndexError and the route answered 500. It is a refused file, with a message."""
    workbook = Workbook(); sheet = workbook.active; sheet.title = 'Employee_List'
    sheet.append(['Synthetic']); sheet.append(['ID', 'Name', 'Hiring Date', 'End Work'])
    out = BytesIO(); workbook.save(out); workbook.close()
    with pytest.raises(ValueError) as raised:
        parse_legacy_department(out.getvalue(), source_identity='synthetic:header-only', year=2026)
    assert 'no employees' in str(raised.value)


def test_an_employee_list_with_no_rows_at_all_is_refused_with_a_message():
    """A sheet with no rows raised IndexError on the header lookup, and the route answered 500."""
    workbook = Workbook(); sheet = workbook.active; sheet.title = 'Employee_List'
    out = BytesIO(); workbook.save(out); workbook.close()
    with pytest.raises(ValueError) as raised:
        parse_legacy_department(out.getvalue(), source_identity='synthetic:empty', year=2026)
    assert 'headers' in str(raised.value)


FULL_NAMES = ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
              'November', 'December')
ARABIC_NAMES = ('يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو', 'يوليو', 'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر',
                'ديسمبر')


def _named_workbook(naming, *, employees=3, year=2025, month_rows=1, extra_sheets=()):
    wb = Workbook(); ws = wb.active; ws.title = 'Employee_List'
    ws.append(['Synthetic']); ws.append(['ID', 'Name', 'Hiring Date', 'End Work'])
    for code in range(1, employees + 1):
        ws.append([code, f'Synthetic employee {code}', date(year, 1, 1), None])
    for month in range(1, 13):
        name = naming(month)
        ws = wb.create_sheet(name); ws.append([f'ATTENDANCE {MONTHS[month - 1]} {year}'])
        ws.append(['ID', 'Name', *range(1, monthrange(year, month)[1] + 1)])
        for row in range(month_rows):
            for code in range(1, employees + 1):
                ws.append([code, f'Synthetic employee {code}', 'P'])
        ws.append(['TOTAL'])
    for extra in extra_sheets:
        wb.create_sheet(extra)
    out = BytesIO(); wb.save(out); wb.close(); return out.getvalue()


@pytest.mark.parametrize('label,naming', [
    ('the exact abbreviation', lambda m: MONTHS[m - 1]),
    ('the abbreviation with a year', lambda m: f'{MONTHS[m - 1]} 2025'),
    ('the full English name', lambda m: FULL_NAMES[m - 1]),
    ('the Arabic name', lambda m: ARABIC_NAMES[m - 1]),
    ('a lowercase abbreviation', lambda m: MONTHS[m - 1].lower()),
    ('a lowercase abbreviation with a dashed year', lambda m: f'{MONTHS[m - 1].lower()}-25'),
])
def test_every_readable_month_tab_name_imports_all_twelve_months(label, naming):
    """A file whose tabs say "January" or "يناير" used to import one month or none: the exact-abbreviation match
    dropped eleven months while accepting the file, and zero-day files came in as twelve notes (reviewer on 19946d3,
    9 Dec 2026). Three employees over 2025 is 1,095 day cells, whatever the tabs are called."""
    result = parse_legacy_department(_named_workbook(naming), source_identity=f'synthetic:{label}', year=2025)
    assert len(result.days) == 3 * 365
    assert not result.issues


def test_two_tabs_naming_the_same_month_are_refused_with_both_names():
    with pytest.raises(ValueError) as refused:
        parse_legacy_department(_named_workbook(lambda m: MONTHS[m - 1], extra_sheets=('January 2025',)),
                                source_identity='synthetic:collision', year=2025)
    message = str(refused.value)
    assert 'Jan' in message and "'Jan'" in message and "'January 2025'" in message


def test_a_missing_month_is_refused_with_the_lost_month_and_the_names_found():
    with pytest.raises(ValueError) as refused:
        parse_legacy_department(_named_workbook(lambda m: 'Sheet7' if m == 7 else MONTHS[m - 1]),
                                source_identity='synthetic:missing', year=2025)
    message = str(refused.value)
    assert 'Jul' in message and 'Sheet7' in message


def test_a_file_that_reads_no_day_cells_is_refused_instead_of_imported_empty():
    with pytest.raises(ValueError) as refused:
        parse_legacy_department(_named_workbook(lambda m: MONTHS[m - 1], month_rows=0),
                                source_identity='synthetic:empty', year=2025)
    assert 'No day cells' in str(refused.value)
