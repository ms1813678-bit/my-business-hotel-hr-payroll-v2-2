"""Every code the attendance, roster and import modules can raise has a readable sentence in all three languages."""
import pathlib, re
from app.attendance_reasons import REASONS, attendance_reason

FILES = [*pathlib.Path("app").glob("attendance_*.py"), *pathlib.Path("app").glob("security_roster*.py")]
SKIP = {"attendance_reasons.py"}


def test_every_raised_code_is_mapped():
    missing = set()
    for path in FILES:
        if path.name in SKIP:
            continue
        for code in re.findall(r'raise ValueError\(\s*"([a-z][a-z0-9_]{6,})"\s*\)', path.read_text(encoding="utf-8")):
            for lang in ("ar", "en", "zh"):
                shown = attendance_reason(ValueError(code), lang)
                if shown is None or shown == code:
                    missing.add((path.name, code))
    assert not missing, sorted(missing)
