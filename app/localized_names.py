"""Pick the department / job-title name for a language. Arabic is primary and the fallback when EN/ZH is empty."""
from __future__ import annotations


def localized(ar: str | None, en: str | None, zh: str | None, language: str) -> str:
    value = {"en": en, "zh": zh}.get(language)
    value = (value or "").strip()
    return value or (ar or "")


def department_name(department, language: str) -> str:
    if department is None:
        return ""
    return localized(department.name, department.name_en, department.name_zh, language)


def employee_position(employee, language: str) -> str:
    return localized(employee.position, employee.position_en, employee.position_zh, language)


def item_department(item, language: str) -> str:
    return localized(item.department_name_snapshot, getattr(item, "department_name_en_snapshot", None), getattr(item, "department_name_zh_snapshot", None), language)


def item_position(item, language: str) -> str:
    return localized(item.position_snapshot, getattr(item, "position_en_snapshot", None), getattr(item, "position_zh_snapshot", None), language)


def employee_name(employee, language: str) -> str:
    """Arabic UI: the Arabic name. EN and ZH UIs: the Latin-letter name; legacy rows without one show the Arabic name."""
    if language in ("en", "zh"):
        latin = (getattr(employee, "full_name_latin", None) or "").strip()
        if latin:
            return latin
    return employee.full_name or ""


def item_employee_name(item, language: str) -> str:
    if language in ("en", "zh"):
        latin = (getattr(item, "employee_name_latin_snapshot", None) or "").strip()
        if latin:
            return latin
    return item.employee_name_snapshot or ""


def branch_name(branch, language: str) -> str:
    return localized(branch.name, branch.name_en, branch.name_zh, language)
