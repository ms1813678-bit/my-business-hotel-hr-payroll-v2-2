"""Mo, 29 Nov 2026 9:13:53, answer '1': always use the fingerprint number or employee code. Punches identified only by a
name shared by several employees stay unmatched with an HR notice and no longer reject the whole upload. A duplicated
code or fingerprint number stays rejected."""
import io

import pytest
from openpyxl import Workbook
from sqlalchemy import delete

from app.attendance_aliases import StrongAliasClash, build_aliases
from app.attendance_punch_review_routes import build_review_view
from app.db import SessionLocal
from app.models import Employee
from tests.test_attendance_fingerprint_identity import add_employee, extra, view, workbook  # noqa: F401
from tests.test_attendance_punch_review_routes import seeded  # noqa: F401


def workbook_by_name(names):
    wb = Workbook(); ws = wb.active; ws.title = 'Att.log report'
    ws.append(['Attendance Record']); ws.append([])
    ws.append(['Att. Time', '', '2026-07-01 ~ 2026-07-31'] + [''] * 6 + ['Tabulation', '', '2026-08-02'])
    ws.append([float(d) for d in range(1, 32)])
    for name in names:
        ws.append(['ID:', '', '', '', '', '', '', '', 'Name:', '', name])
        row = [''] * 31; row[0] = '08:0016:00'; row[1] = '09:00'
        ws.append(row)
    out = io.BytesIO(); wb.save(out)
    return out.getvalue()


def two_same_name(db):
    add_employee(db, db_department(db), 'SYN-ID-A', 'F-502', 'Synthetic Same Name')
    add_employee(db, db_department(db), 'SYN-ID-B', 'F-503', 'Synthetic Same Name')


def db_department(db):
    from sqlalchemy import select
    from app.models import Department
    return db.scalar(select(Department.id).order_by(Department.id))


def test_mos_example_two_same_name_employees_and_a_file_by_fingerprint_number_is_reviewed_for_both(extra):
    with SessionLocal.begin() as db:
        two_same_name(db)
    one = view(workbook(['F-502']))
    both = view(workbook(['F-502', 'F-503']))
    assert one['total_days'] > 0 and both['total_days'] == 2 * one['total_days']
    assert both['unmatched'] == 0 and both['name_clashes'] == []        # nothing unmatched, so no notice


def test_punches_identified_only_by_the_shared_name_stay_unmatched_and_are_reported(extra):
    base = view(workbook(['7']))['unmatched']
    with SessionLocal.begin() as db:
        two_same_name(db)
    result = view(workbook_by_name(['Synthetic Same Name']))
    assert result['total_days'] == 0 and result['cards'] == []
    assert result['unmatched'] == base + 3          # the 3 punches of that row are counted as unmatched, never given to one of the two
    assert result['name_clashes'] == ['Synthetic Same Name']


def test_this_screen_never_matches_by_name_so_a_unique_name_is_unmatched_too_and_shows_no_notice(extra):
    base = view(workbook(['7']))['unmatched']
    with SessionLocal.begin() as db:
        add_employee(db, db_department(db), 'SYN-ID-A', 'F-505', 'Synthetic Unique Name')
    result = view(workbook_by_name(['Synthetic Unique Name']))
    assert result['total_days'] == 0 and result['unmatched'] == base + 3 and result['name_clashes'] == []


def test_the_notice_also_appears_when_the_file_has_an_unknown_number_and_a_clash_exists(extra):
    with SessionLocal.begin() as db:
        two_same_name(db)
    assert view(workbook(['99999']))['name_clashes'] == ['Synthetic Same Name']


def test_a_name_equal_to_another_employees_code_is_left_out_not_refused(extra):
    with SessionLocal.begin() as db:
        add_employee(db, db_department(db), 'SYN-ID-A', 'F-506', 'SYN-ID-B')
        add_employee(db, db_department(db), 'SYN-ID-B', 'F-507', 'Synthetic Other')
    result = view(workbook(['SYN-ID-B']))
    assert result['total_days'] > 0     # not refused; matched by the code of the second employee


def test_a_code_equal_to_another_employees_fingerprint_number_is_still_refused(extra):
    with SessionLocal.begin() as db:
        add_employee(db, db_department(db), 'SYN-ID-A', 'SYN-ID-B', 'Synthetic IdA')
        add_employee(db, db_department(db), 'SYN-ID-B', 'F-508', 'Synthetic IdB')
    with pytest.raises(ValueError, match='ambiguous_employees'):
        view(workbook(['7']))


def test_the_review_page_template_shows_the_notice_only_when_there_are_clashing_names():
    html = open('app/templates/attendance_punch_review.html', encoding='utf-8').read()
    assert '{% if view.name_clashes %}' in html and 'لم تُطابَق البصمات المعرَّفة بالاسم فقط' in html


# ---- pure helper -------------------------------------------------------------------------------------------------
def test_helper_unique_names_and_strong_ids_are_aliases():
    aliases, clashes = build_aliases([(1, 'C1', 'F1', 'Ali Hassan'), (2, 'C2', None, 'Omar Said')])
    assert aliases == {'C1': 1, 'F1': 1, 'Ali Hassan': 1, 'C2': 2, 'Omar Said': 2} and clashes == []


def test_helper_a_shared_name_is_left_out_whatever_the_spacing_or_case_and_the_codes_stay():
    aliases, clashes = build_aliases([(1, 'C1', 'F1', 'Ahmed  Mohamed'), (2, 'C2', 'F2', 'ahmed mohamed'), (3, 'C3', 'F3', 'AHMED MOHAMED')])
    assert clashes == ['Ahmed  Mohamed'] and set(aliases) == {'C1', 'F1', 'C2', 'F2', 'C3', 'F3'}


def test_helper_the_same_employee_listing_a_name_twice_is_not_a_clash():
    aliases, clashes = build_aliases([(1, 'C1', 'F1', 'Ali Hassan'), (1, 'C1', 'F1', 'ali hassan')])
    assert clashes == [] and 'Ali Hassan' in aliases


@pytest.mark.parametrize("rows", [
    [(1, 'C1', 'F1', 'A'), (2, 'C1', 'F2', 'B')],        # same code
    [(1, 'C1', 'F1', 'A'), (2, 'C2', 'F1', 'B')],        # same fingerprint number
    [(1, 'C1', 'F1', 'A'), (2, 'F1', 'F9', 'B')],        # a code equal to another's fingerprint number
    [(1, 'c1', 'F1', 'A'), (2, ' C1 ', 'F2', 'B')],      # same after normalizing
])
def test_helper_a_strong_identifier_shared_by_two_employees_is_refused(rows):
    with pytest.raises(StrongAliasClash):
        build_aliases(rows)


def test_helper_a_name_equal_to_another_employees_strong_id_is_a_clash_but_equal_to_its_own_is_fine():
    aliases, clashes = build_aliases([(1, 'C1', 'F1', 'C2'), (2, 'C2', 'F2', 'Omar')])
    assert clashes == ['C2'] and aliases['C2'] == 2
    aliases, clashes = build_aliases([(1, 'C1', 'F1', 'C1')])
    assert clashes == [] and aliases['C1'] == 1


def test_helper_blank_names_and_ids_are_ignored_and_clash_names_are_sorted():
    aliases, clashes = build_aliases([(1, 'C1', None, ''), (2, 'C2', '', None), (3, 'C3', 'F3', 'Zed'), (4, 'C4', 'F4', 'Zed'),
                                      (5, 'C5', 'F5', 'Amr'), (6, 'C6', 'F6', 'Amr'), (7, 'C7', 'F7', 'Mia'), (8, 'C8', 'F8', 'Mia')])
    assert clashes == ['Amr', 'Mia', 'Zed'] and 'C1' in aliases and '' not in aliases


def test_with_no_registered_employees_the_review_says_so():
    from app.attendance_punch_review_routes import _aliases

    class Empty:
        def scalars(self, _query):
            return self

        def all(self):
            return []
    with pytest.raises(ValueError, match='no_employees'):
        _aliases(Empty())
