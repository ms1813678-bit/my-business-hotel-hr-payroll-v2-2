import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PINS = ROOT / "verification/windows_integrated_candidate/PRODUCT-SHA256.json"


def test_candidate_product_pins_match_committed_files():
    source = json.loads((PINS.parent / 'SOURCE-SHA256.json').read_text())
    pins = {**source, **json.loads(PINS.read_text())}
    assert pins
    for rel, pin in pins.items():
        actual = hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()
        assert actual == pin, rel


def test_pinned_files_are_protected_from_line_ending_conversion():
    # Windows checkout converts text files to CRLF, changing the pinned bytes.
    rules = (ROOT / '.gitattributes').read_text().splitlines()
    pins = {**json.loads((PINS.parent / 'SOURCE-SHA256.json').read_text()), **json.loads(PINS.read_text())}
    patterns = [line.split()[0] for line in rules if line.strip() and not line.startswith('#') and line.split()[1:] == ['-text']]
    from fnmatch import fnmatchcase
    for rel in pins:
        assert any(fnmatchcase(rel, pattern.replace('**', '*')) for pattern in patterns), rel
        assert b'\r\n' not in (ROOT / rel).read_bytes(), rel


def test_the_pin_refresh_script_is_the_only_door(tmp_path, monkeypatch):
    """Main, 9 Dec 2026: the pin is refreshed by the script, never by hand. It refuses a stale pin in --check mode and a
    listed file that no longer exists, so a hand edit cannot quietly leave the pin pointing at bytes that moved."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "refresh_product_pin", ROOT / "verification/windows_integrated_candidate/refresh_product_pin.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    pin_file = tmp_path / "PRODUCT-SHA256.json"
    source_file = tmp_path / "SOURCE-SHA256.json"
    pin_file.write_text(json.dumps({"a.py": "0" * 64}, indent=2) + "\n", encoding="utf-8")
    source_file.write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(mod, "PIN_FILE", pin_file)
    monkeypatch.setattr(mod, "SOURCE_FILE", source_file)
    assert mod.main(["--repo", str(tmp_path), "--check"]) == 1          # stale before the refresh
    assert mod.main(["--repo", str(tmp_path)]) == 0                     # the script writes it
    assert mod.main(["--repo", str(tmp_path), "--check"]) == 0          # and it is clean afterwards
    (tmp_path / "a.py").unlink()
    try:
        mod.main(["--repo", str(tmp_path)])
    except SystemExit as stop:
        assert stop.code == 2
    else:                                                               # pragma: no cover
        raise AssertionError("a missing listed file must not pass")
