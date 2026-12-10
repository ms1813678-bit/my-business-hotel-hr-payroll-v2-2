"""Names shown in the UI. Departments and job titles are English only in every language (Mo, 1 Dec 2026): the
English value is shown when it exists, the stored value otherwise (legacy rows). Branches keep per-language names."""
from __future__ import annotations


def localized(ar: str | None, en: str | None, zh: str | None, language: str) -> str:
    value = {"en": en, "zh": zh}.get(language)
    value = (value or "").strip()
    return value or (ar or "")


def english_first(stored: str | None, en: str | None) -> str:
    return ((en or "").strip()) or (stored or "")


def department_name(department, language: str) -> str:
    if department is None:
        return ""
    return english_first(department.name, department.name_en)


def employee_position(employee, language: str) -> str:
    return english_first(employee.position, employee.position_en)


def item_department(item, language: str) -> str:
    return english_first(item.department_name_snapshot, getattr(item, "department_name_en_snapshot", None))


def item_position(item, language: str) -> str:
    return english_first(item.position_snapshot, getattr(item, "position_en_snapshot", None))


def employee_name(employee, language: str) -> str:
    """Arabic UI: the Arabic name. EN and ZH UIs: the Latin-letter name, generated when HR stored none.

    Mo, 1 Dec 2026: names are entered in Arabic and the Latin spelling appears in the English and Chinese pages, so a
    live employee's name is spelled by app/ar_translit.latin_name (the stored Latin spelling wins inside it) instead of
    reading the column here (Main, 10 Dec 2026: one fix in this file rather than one per screen).
    """
    if language in ("en", "zh"):
        from app.ar_translit import latin_name
        return latin_name(employee) or (employee.full_name or "")
    return employee.full_name or ""


def item_employee_name(item, language: str) -> str:
    """A frozen payroll or document snapshot: the Latin spelling on EN and ZH sheets, the Arabic on an Arabic one.

    The snapshot is written when the payroll run is built, so a run closed before the Latin snapshot was filled still
    carries an empty one: the spelling is produced here at print time as well (Main, 10 Dec 2026).
    """
    from app.ar_translit import document_person_name
    return document_person_name(item, language)


def branch_name(branch, language: str) -> str:
    return localized(branch.name, branch.name_en, branch.name_zh, language)
