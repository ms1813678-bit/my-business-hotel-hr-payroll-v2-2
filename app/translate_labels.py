"""Label shown under a field that was pre-filled by the automatic translation.
Each text is an (ar, en, zh) triple; the Arabic text is the i18n key, merged at the bottom of app/i18n.py."""
from __future__ import annotations

TRIPLES = (
    ("ترجمة تلقائية", "Automatic translation", "自动翻译"),
)


def catalogs() -> tuple[dict[str, str], dict[str, str]]:
    return {a: e for a, e, _ in TRIPLES}, {a: z for a, _, z in TRIPLES}
