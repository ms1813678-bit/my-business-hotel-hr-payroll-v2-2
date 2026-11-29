"""One-time identity backfill runner (item 6و, Mo START 29 Nov 2026, relayed via main).

Journals the national_id / fingerprint_id values that existed before Q3 started syncing
them, so every device receives them on its next pull. Runs ONCE after deploy; a marker row
in system_settings makes a second run refuse unless --force is given. The backfill service
(app/sync_backfill.py, reviewer-CLEAR) is itself idempotent; this command adds the
operator-facing guard rails (procedure: WRITER DEFAULT, accepted 29 Nov):

  1. the same advisory lock the push route takes, so no device push races the backfill;
  2. refuses while a restore holds the authenticated read gate;
  3. one transaction: an interruption rolls everything back (rule 6);
  4. the one-time marker in system_settings;
  5. an audit-log row with the actor and COUNTS ONLY - never an id value;
  6. a trilingual summary for the operator;
  7. a run with nothing to do still records the marker.

Usage:
    python -m app.sync_ids_backfill_cli [--lang ar|en|zh] [--actor NAME] [--force]

The interface language follows --lang, then the MYHOTEL_LANG environment variable, and
defaults to Arabic like the app.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select, text

from app.config import Settings
from app.db import SessionLocal
from app.i18n import LANGUAGES
from app.models import AuditLog, Employee, SystemSetting
from app.restore_lock import acquire_authenticated_read_lock
from app.sync_backfill import BACKFILL_FIELDS, journal_existing_identity_values

MARKER_KEY = "sync_ids_backfill_done"

_MESSAGES = {
    "invalid_language": {
        "ar": "لغة غير معروفة: {lang}",
        "en": "Unknown language: {lang}",
        "zh": "未知语言:{lang}",
    },
    "gate_busy": {
        "ar": "استعادة قيد التنفيذ حاليًا؛ أعد المحاولة بعد انتهائها.",
        "en": "A restore is running; try again after it finishes.",
        "zh": "正在执行恢复;请在恢复完成后重试。",
    },
    "already_done": {
        "ar": "تم ترحيل قيم الهوية من قبل ({when})؛ استخدم --force لإعادة التشغيل.",
        "en": "Identity values were already journaled ({when}); use --force to run again.",
        "zh": "身份字段值已完成回填({when});如需重新运行请使用 --force。",
    },
    "summary": {
        "ar": "الموظفون: {employees}؛ القيم المؤهلة: {eligible}؛ المرحّلة الآن: {written}؛ المتخطاة: {skipped}",
        "en": "Employees: {employees}; eligible values: {eligible}; journaled now: {written}; skipped: {skipped}",
        "zh": "员工数:{employees};符合条件的值:{eligible};本次回填:{written};跳过:{skipped}",
    },
    "done": {
        "ar": "اكتمل الترحيل وسجلت علامة التشغيل لمرة واحدة.",
        "en": "Backfill committed and the one-time marker recorded.",
        "zh": "回填已提交,一次性运行标记已记录。",
    },
}


def _resolve_language(cli_value: str | None) -> str:
    candidate = (cli_value or os.environ.get("MYHOTEL_LANG") or "ar").strip().lower()
    return candidate if candidate in LANGUAGES else "ar"


def _msg(key: str, lang: str, **fields) -> str:
    return _MESSAGES[key][lang].format(**fields)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.sync_ids_backfill_cli",
        description="One-time journal of pre-Q3 national id / fingerprint values so devices receive them.",
    )
    parser.add_argument("--lang", help="Interface language (default: MYHOTEL_LANG or ar).")
    parser.add_argument("--actor", default="sync-backfill-cli", help="Name recorded in the audit log and marker.")
    parser.add_argument("--force", action="store_true", help="Run again even though the one-time marker exists.")
    args = parser.parse_args(argv)
    if args.lang is not None and args.lang.strip().lower() not in LANGUAGES:
        print(_msg("invalid_language", "en", lang=args.lang), file=sys.stderr)
        return 2
    lang = _resolve_language(args.lang)

    settings = Settings()
    with SessionLocal() as db:
        try:
            acquire_authenticated_read_lock(db)   # guard rail 2: refuse while a restore owns the gate
        except HTTPException:
            print(_msg("gate_busy", lang))
            return 1
        if db.get_bind().dialect.name == "postgresql":   # guard rail 1: no device push races the backfill
            db.execute(text("SELECT pg_advisory_xact_lock(hashtext('sync:push'))"))
        marker = db.get(SystemSetting, MARKER_KEY)
        if marker is not None and not args.force:   # guard rail 4
            print(_msg("already_done", lang, when=marker.value))
            return 1
        employees = db.scalars(select(Employee).where(Employee.sync_uid.is_not(None))).all()
        eligible = sum(1 for emp in employees for field in BACKFILL_FIELDS
                       if getattr(emp, field) is not None and str(getattr(emp, field)).strip())
        written = journal_existing_identity_values(db, main_device_id=settings.sync_device_id)
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        # guard rail 5: counts only in the audit row, never an id value
        db.add(AuditLog(actor=args.actor, action="sync_ids_backfill", entity_type="sync",
                        entity_id=MARKER_KEY, old_value=None,
                        new_value=f"employees={len(employees)}; eligible={eligible}; written={written}",
                        reason="One-time identity backfill after the Q3 deploy"))
        if marker is None:
            db.add(SystemSetting(key=MARKER_KEY, value=stamp, updated_by=args.actor))
        else:
            marker.value, marker.updated_by = stamp, args.actor
        db.commit()   # guard rail 3: anything before this line rolls back as one piece
    print(_msg("summary", lang, employees=len(employees), eligible=eligible,
               written=written, skipped=eligible - written))
    print(_msg("done", lang))
    return 0


if __name__ == "__main__":
    sys.exit(main())
