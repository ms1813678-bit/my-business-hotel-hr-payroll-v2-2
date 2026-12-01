"""Label shown under a field that was pre-filled by the automatic translation suggestion.
Each text is an (ar, en, zh) triple; the Arabic text is the i18n key, merged at the bottom of app/i18n.py."""
from __future__ import annotations

TRIPLES = (
    ("اقتراح تلقائي، راجعه قبل الحفظ", "Automatic suggestion, review before saving", "自动建议，保存前请核对"),
)


def catalogs() -> tuple[dict[str, str], dict[str, str]]:
    return {a: e for a, e, _ in TRIPLES}, {a: z for a, _, z in TRIPLES}
