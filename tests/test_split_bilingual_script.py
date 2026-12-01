"""H38: the collision check of scripts/split_bilingual.py was dead, and the script rewrote files with no dry run."""
import hashlib
from pathlib import Path

from scripts import split_bilingual

ROOT = Path(__file__).resolve().parents[1]


def test_collision_is_reported_when_the_arabic_part_already_has_its_own_entry():
    en = {"حفظ / Save": "Save", "حفظ": "Store", "إلغاء / Cancel": "Cancel"}
    pairs = split_bilingual.collect_pairs(en)
    assert pairs == {"حفظ / Save": "حفظ", "إلغاء / Cancel": "إلغاء"}
    assert split_bilingual.find_collisions(pairs, en) == [("حفظ / Save", "حفظ", "Store", "Save")]


def _digest():
    h = hashlib.sha256()
    for p in [ROOT / "app" / "i18n.py", *sorted((ROOT / "app" / "templates").glob("*.html"))]:
        h.update(p.read_bytes())
    return h.hexdigest()


def test_default_run_is_a_dry_run_and_writes_nothing(capsys):
    before = _digest()
    split_bilingual.main([])
    assert _digest() == before
    assert "dry run" in capsys.readouterr().out.lower()
