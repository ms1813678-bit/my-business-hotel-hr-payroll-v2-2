"""Every code the attendance, roster and import modules can raise has a readable sentence in all three languages."""
import pathlib, re
from app.attendance_reasons import REASONS, UNMAPPED_CODE_TEXT, attendance_reason, reason_text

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


def test_a_code_no_map_knows_prints_a_sentence_never_the_code():
    """a stored code that reaches the owner as itself is the defect, mapped or not yet mapped."""
    for language in ("ar", "en", "zh"):
        shown = reason_text("a_code_no_map_knows", language)
        assert shown == UNMAPPED_CODE_TEXT[language]
        assert "a_code_no_map_knows" not in shown
    # A sentence with spaces in it is already readable and stays exactly as it is.
    assert reason_text("The file has no header row.", "ar") == "The file has no header row."

def test_a_mistyped_amount_or_day_count_reads_as_a_sentence_in_every_language():
    """«مشكلة في هذا السطر» for a mistyped amount, and an English sentence on an Arabic page, told the owner nothing
    about what to correct (16 Dec 2026)."""
    from app.attendance_reasons import UNFILLED_REASON_TEXT  # noqa: F401  (kept for the module's own guard)

    for code in ("money_value_is_not_a_number", "The number of days must be a number."):
        assert code in REASONS, code
        for language in ("ar", "en", "zh"):
            shown = reason_text(code, language)
            assert shown == REASONS[code][("ar", "en", "zh").index(language)], (code, language, shown)
            assert shown != UNMAPPED_CODE_TEXT[language], (code, language)
            if " " not in code:
                assert code not in shown, (code, language, shown)
