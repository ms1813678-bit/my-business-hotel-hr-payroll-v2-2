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
