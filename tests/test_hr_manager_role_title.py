"""The role shown as "system admin" (مدير النظام) is displayed as "HR manager" everywhere (display text only).

Internal role codes, database values and audit action codes are unchanged.
The boot-failure messages (launcher, launch_guard, launcher_text) keep the
old wording on purpose: they mean the technical person who installs the
program, not the HR manager. Standard library only, no database.
"""
from __future__ import annotations

from pathlib import Path

from app import dependencies, i18n

ROOT = Path(__file__).resolve().parents[1]
OLD_AR = "مدير النظام"
NEW_AR = "مدير الموارد البشرية"
# Technical-support wording, intentionally unchanged.
ALLOWED_OLD = {
    "app/launcher.py", "app/launch_guard.py", "app/launcher_text.py",
    "app/leave_policy_effective.py",  # code comment quoting an old note
    # technical failure message: the reader is told to call the technician who installed the system, not the HR manager role
    "app/refusal_messages.py",
}
# Mo's approved restore sentence (wording batch line 14, his "1" at 16:26 on 3 Dec 2026)
# uses the old title for the technical administrator stored in the backup; allow it verbatim.
APPROVED_RESTORE_SENTENCE = "عند الاستعادة على جهاز جديد سجّل الدخول ببيانات مدير النظام المحفوظة في النسخة."
# technical failure message: the reader is told to call the technician who installed the system, not the HR manager role
TECHNICAL_FAILURE_SENTENCE = "حدث خطأ غير متوقع. أعد المحاولة، وإذا تكرر كلّم مدير النظام."
ALLOWED_OLD_SNIPPETS = {
    "app/i18n.py": [APPROVED_RESTORE_SENTENCE, TECHNICAL_FAILURE_SENTENCE],
    "app/templates/backup.html": [APPROVED_RESTORE_SENTENCE],
    "tests/test_backup_routes.py": [APPROVED_RESTORE_SENTENCE],
}
SCAN_SUFFIXES = {".py", ".html", ".md"}
SKIP_PARTS = {".git", "__pycache__", "alembic", "verification", ".venv", "node_modules"}
# Ledger, notebook and changelog are owned elsewhere and keep history verbatim.
SKIP_FILES = {"CHANGELOG.md", "docs/PROJECT_DECISIONS_NOTEBOOK_AR.md", "docs/CENTRAL_EXECUTION_LEDGER_AR.md",
              "tests/test_hr_manager_role_title.py"}


# The launcher's startup-failure sentences keep the old title on purpose (see the module docstring): the reader is
# told to call the technician who installed the program. Their catalog copies live in app/i18n.py, so the lines that
# say the program did not start are dropped before the scan.
BOOT_FAILURE_MARKER = "لم يبدأ التشغيل"


def has_old(path, rel):
    text = path.read_text(encoding="utf-8")
    for snippet in ALLOWED_OLD_SNIPPETS.get(rel, []):
        text = text.replace(snippet, "")
    text = "\n".join(line for line in text.splitlines() if BOOT_FAILURE_MARKER not in line)
    return OLD_AR in text


def _visible_files():
    for path in ROOT.rglob("*"):
        if path.suffix not in SCAN_SUFFIXES or not path.is_file():
            continue
        rel = path.relative_to(ROOT).as_posix()
        if SKIP_PARTS & set(path.relative_to(ROOT).parts) or rel in SKIP_FILES:
            continue
        yield rel, path


def test_role_label_is_hr_manager_and_internal_code_unchanged():
    assert dependencies.ROLE_SYSTEM_ADMIN == "system_admin"
    assert dependencies.ROLE_LABELS[dependencies.ROLE_SYSTEM_ADMIN] == NEW_AR
    assert dependencies.ROLE_LABELS[dependencies.ROLE_FINANCE] == "مدير المالية"
    assert dependencies.ROLE_LABELS[dependencies.ROLE_ASSISTANT] == "مساعد المدير"


def test_old_arabic_title_survives_only_in_the_allowed_technical_files():
    offenders = [rel for rel, path in _visible_files()
                 if rel not in ALLOWED_OLD and not rel.startswith("tests/") and has_old(path, rel)]
    assert offenders == []


def test_tests_no_longer_use_the_old_title():
    offenders = [rel for rel, path in _visible_files()
                 if rel.startswith("tests/") and has_old(path, rel)]
    assert offenders == []


def test_translations_of_the_role_title():
    en = i18n.EN
    zh = i18n.ZH
    assert en[NEW_AR] == "HR Manager"
    assert zh[NEW_AR] == "人力资源经理"
    assert OLD_AR not in en and OLD_AR not in zh


def test_no_dictionary_entry_still_calls_the_role_system_administrator():
    for name, table in (("EN", i18n.EN), ("ZH", i18n.ZH)):
        for key, value in table.items():
            if NEW_AR in key:
                assert "ystem admin" not in value, (name, key)
                assert "系统管理员" not in value, (name, key)
                assert OLD_AR not in key


def test_known_role_phrases_translate_with_the_new_title():
    pairs = {
        "رموز استعادة مدير الموارد البشرية": ("HR Manager recovery codes", "人力资源经理恢复代码"),
        "لا يمكن تعطيل حساب مدير الموارد البشرية الوحيد.": ("The sole HR Manager account cannot be deactivated.", "不能停用唯一的人力资源经理账户。"),
        "استعادة كلمة مرور مدير الموارد البشرية برمز استعادة": ("HR Manager password recovered with a recovery code", "人力资源经理已使用恢复代码找回密码"),
    }
    for key, (en, zh) in pairs.items():
        assert i18n.EN[key] == en, key
        assert i18n.ZH[key] == zh, key


def test_boot_messages_keep_technical_wording():
    text = (ROOT / "app" / "launcher_text.py").read_text(encoding="utf-8")
    assert "HR Manager" not in text and NEW_AR not in text
