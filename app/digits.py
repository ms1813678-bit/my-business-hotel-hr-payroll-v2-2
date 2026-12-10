"""Digits are always 0-9 in every language, screen and report, except the two printed forms the exemption list names
(Mo, 1 Dec 2026): `DIGITS_UNCHANGED_PATHS` in `app/main.py:864` leaves `/forms/salary-certificate` and
`/forms/clearance` exactly as they were. Arabic-Indic and Persian digits are mapped to Western digits at the output
layers; input normalisers keep accepting both."""
from __future__ import annotations

_WESTERN = str.maketrans("\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669"
                         "\u06f0\u06f1\u06f2\u06f3\u06f4\u06f5\u06f6\u06f7\u06f8\u06f9", "01234567890123456789")


def western_digits(value):
    return value.translate(_WESTERN) if isinstance(value, str) else value
