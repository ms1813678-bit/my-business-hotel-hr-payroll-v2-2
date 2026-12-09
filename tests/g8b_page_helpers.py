import re


def page_text(html: str) -> str:
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    return re.sub(r"\s+", " ", re.sub(r"(?s)<[^>]+>", " ", html))


def scripts(text: str):
    ar = sum(1 for ch in text if "\u0600" <= ch <= "\u06ff")
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    lat = sum(1 for ch in text if ch.isascii() and ch.isalpha())
    return ar, cjk, lat
