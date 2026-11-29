"""Every visible Arabic string of the Telegram alert settings block has an English and a Chinese
translation, and neither translation keeps Arabic letters (three-language purity rule)."""
import re
from pathlib import Path

from app.i18n import EN, ZH

ARABIC = re.compile("[\u0600-\u06FF]")
TEMPLATE = Path(__file__).resolve().parents[1] / "app" / "templates" / "password.html"


def _telegram_block() -> str:
    text = TEMPLATE.read_text(encoding="utf-8")
    start = text.index('id="telegram-settings"')
    return text[start:]


def _arabic_strings(block: str):
    block = re.sub(r"\{%.*?%\}|\{\{.*?\}\}", "|", block, flags=re.S)
    for chunk in re.findall(r">([^<>]+)<|(?:placeholder|title|aria-label|value)=\"([^\"]+)\"", block):
        for piece in chunk:
            for part in piece.split("|"):
                part = " ".join(part.split())
                if ARABIC.search(part):
                    yield part


def test_block_is_found_and_has_strings():
    strings = set(_arabic_strings(_telegram_block()))
    assert len(strings) >= 25, strings


def test_every_string_has_clean_en_and_zh():
    missing_en, missing_zh, dirty = [], [], []
    for s in sorted(set(_arabic_strings(_telegram_block()))):
        if s in {"العربية", "الإنجليزية", "الصينية"}:
            continue  # language names are shown in their own language elsewhere
        if s not in EN:
            missing_en.append(s)
        elif ARABIC.search(EN[s]):
            dirty.append(("en", s))
        if s not in ZH:
            missing_zh.append(s)
        elif ARABIC.search(ZH[s]):
            dirty.append(("zh", s))
    assert not missing_en, missing_en
    assert not missing_zh, missing_zh
    assert not dirty, dirty
