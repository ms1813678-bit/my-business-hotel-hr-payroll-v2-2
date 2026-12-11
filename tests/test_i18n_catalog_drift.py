"""The catalog-drift gate fails from both sides: a sentence changed in the reason table and one changed in the catalog."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import i18n
from app.attendance_reasons import REASONS
from app.refusal_messages import OWNER_MESSAGES
from scripts.i18n_catalog_drift import drift_pairs


def test_no_sentence_reads_differently_in_the_two_catalogs():
    """The tree itself: every sentence that lives twice reads the same in English and in Chinese."""
    assert not drift_pairs()


def test_a_sentence_changed_in_the_reason_table_is_caught_in_both_languages():
    """Direction one: the reason table moves and the catalog stays, so both languages are named."""
    code = "csv_encoding_not_supported"
    arabic, english, chinese = REASONS[code]
    changed = dict(REASONS)
    changed[code] = (arabic, english + " (changed)", chinese + " (changed)")
    drifted = drift_pairs(reasons=changed)
    assert (code, "EN") in drifted and (code, "ZH") in drifted


def test_a_sentence_changed_in_the_catalog_is_caught_in_both_languages():
    """Direction two: the catalog moves and the reason table stays."""
    code = "unreadable_file"
    arabic, english, chinese = REASONS[code]
    english_catalog, chinese_catalog = dict(i18n.EN), dict(i18n.ZH)
    english_catalog[arabic] = english + " (changed)"
    chinese_catalog[arabic] = chinese + " (changed)"
    drifted = drift_pairs(english=english_catalog, chinese=chinese_catalog)
    assert (code, "EN") in drifted and (code, "ZH") in drifted


def test_a_reworded_sentence_that_loses_its_catalog_entry_is_not_caught_here():
    """The gate's limit, recorded as a test so nobody reads it as coverage: a sentence with no catalog entry is not
    compared. The reason table carries all three languages itself, so the screen still reads correctly; the stale
    catalog entry it left behind is caught by nothing automatic."""
    code = "csv_encoding_not_supported"
    arabic, english, chinese = REASONS[code]
    changed = dict(REASONS)
    changed[code] = (arabic + " (reworded)", english, chinese)
    assert drift_pairs(reasons=changed) == drift_pairs()


def test_the_screen_copy_of_a_refusal_is_compared_through_the_reason_table():
    """The sentence the security-department screen reads is the reason table's own sentence, so it is compared there."""
    arabic = OWNER_MESSAGES["security_department_not_configured"][1]
    assert arabic == REASONS["security_department_not_configured"][0]
    english_catalog = dict(i18n.EN)
    english_catalog[arabic] = "something else"
    assert ("security_department_not_configured", "EN") in drift_pairs(english=english_catalog)


def test_the_security_department_refusal_is_compared():
    """The sentence the reviewer mutated: it must read the same everywhere, and it is in the comparison's reach."""
    assert "Security Dept" in REASONS["security_department_not_configured"][0]
    assert "security_department_not_configured" not in {code for code, _language in drift_pairs()}
