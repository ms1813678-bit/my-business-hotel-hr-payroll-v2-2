"""The single seam tests use to build an attendance month (U0).

Today a month needs a program batch and a fingerprint batch. When the program report is removed (U12), ONLY this helper
changes; tests that call it keep working. New tests must use it instead of building batches by hand.
"""
from datetime import date, datetime

from app.attendance_workflow import persist_attendance_import


def _events(kind, rows, source_type):
    out = []
    for index, (employee_id, code, name, at) in enumerate(rows):
        out.append({"employee_id": employee_id, "raw_employee_code": code, "raw_employee_name": name, "punch_at": at,
                    "raw_timestamp": at.strftime("%H:%M"),
                    "event_type": kind if kind else "PUNCH", "source_sheet": "S", "source_row": index + 2, "event_index": 0})
    return out


def seed_month_batches(db, *, period_start: date, period_end: date, punches, actor="hr-admin"):
    """punches: list of (employee_id, code, name, datetime). Returns (program_batch, fingerprint_batch)."""
    program = persist_attendance_import(db, file_bytes=b"seed-program-" + period_start.isoformat().encode(),
                                        filename="program.xlsx", actor=actor, parsed={
        "source_type": "program_report", "period_start": period_start, "period_end": period_end,
        "events": _events("IN", punches, "program_report"), "issues": []})
    fingerprint = persist_attendance_import(db, file_bytes=b"seed-fp-" + period_start.isoformat().encode(),
                                            filename="fingerprint.xlsx", actor=actor, parsed={
        "source_type": "fingerprint", "period_start": period_start, "period_end": period_end,
        "events": _events(None, punches, "fingerprint"), "issues": []})
    return program, fingerprint
