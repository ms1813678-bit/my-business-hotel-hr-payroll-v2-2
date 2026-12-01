"""PERF: the Arabic reshaper is built once, not once per PDF cell; shaped output is unchanged."""
import arabic_reshaper
from bidi.algorithm import get_display
from xml.sax.saxutils import escape

from app import reports

SAMPLES = ["محمد أحمد", "قسم الاستقبال", "الراتب الأساسي"]


def test_reshaper_constructed_once_and_output_identical(monkeypatch):
    built = []
    real = arabic_reshaper.ArabicReshaper

    class Counting(real):
        def __init__(self, *a, **k):
            built.append(1)
            super().__init__(*a, **k)

    monkeypatch.setattr(arabic_reshaper, "ArabicReshaper", Counting)
    reports._arabic_reshaper_cache_clear()
    out = [[reports._pdf_cell(s) for s in SAMPLES] for _ in range(50)]
    assert len(built) == 1
    fresh = real(configuration={"support_ligatures": False})
    expected = [escape(get_display(fresh.reshape(s))) for s in SAMPLES]
    assert all(row == expected for row in out)
    assert expected[0] != SAMPLES[0]  # shaping really happened
