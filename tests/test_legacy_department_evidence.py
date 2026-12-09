from calendar import monthrange
from datetime import date
from hashlib import sha256
from io import BytesIO

import pytest
from openpyxl import Workbook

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
