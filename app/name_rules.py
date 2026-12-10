"""Strict entry rules (Mo, 1 Dec 2026): employee names in Arabic letters only (the English name is made by the
system), department and job-title names in English only. Used by the routes; the forms carry the same patterns."""
from __future__ import annotations

import re

# Arabic letters (hamza to yeh), tashkeel, alef wasla, spaces. No digits, no Latin, no Han.
ARABIC_NAME_RE = re.compile(r"^[\u0621-\u063A\u0641-\u064A\u064B-\u0652\u0670\u0671]+(?: [\u0621-\u063A\u0641-\u064A\u064B-\u0652\u0670\u0671]+)*$")
# Latin letters and digits, with the punctuation hotel titles use: Food & Beverage, Front Office (Night), F/B.
ENGLISH_TEXT_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9 &'.,()/-]*[A-Za-z0-9.)])?$")
LATIN_NAME_RE = re.compile(r"^[A-Za-z](?:[A-Za-z .'-]*[A-Za-z.])?$")

# The form patterns are the same rule as the REs above, anchored at both ends: the old unanchored patterns accepted a
# name with a space at either end, so the browser let through what the server then refused, or a stored name printed
# with the stray space (review, 10 Dec 2026).
ARABIC_NAME_PATTERN = (r"^[\u0621-\u063A\u0641-\u064A\u064B-\u0652\u0670\u0671]+"
                       r"(?: [\u0621-\u063A\u0641-\u064A\u064B-\u0652\u0670\u0671]+)*$")
ENGLISH_TEXT_PATTERN = r"^[A-Za-z0-9](?:[A-Za-z0-9 &'.,()/\-]*[A-Za-z0-9.)])?$"


def arabic_name_ok(value: str) -> bool:
    return bool(ARABIC_NAME_RE.match((value or "").strip())) and len(value.strip()) <= 200


def english_text_ok(value: str) -> bool:
    return bool(ENGLISH_TEXT_RE.match((value or "").strip())) and len(value.strip()) <= 100


def latin_name_ok(value: str) -> bool:
    return bool(LATIN_NAME_RE.match((value or "").strip())) and len(value.strip()) <= 200
