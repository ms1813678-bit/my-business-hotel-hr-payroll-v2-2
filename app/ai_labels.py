"""Assistant screen labels (Mo's pick: model-state badge on top, chip per answer, status line at the bottom).
Each text is an (ar, en, zh) triple; the Arabic text is the i18n key, merged at the bottom of app/i18n.py."""
from __future__ import annotations

TRIPLES = (
    ("النموذج: يعمل محليًا", "Model: running locally", "模型：本地运行"),
    ("النموذج: نائم", "Model: asleep", "模型：休眠"),
    ("النموذج: غير متاح، تعمل الإجابات المهيكلة", "Model: unavailable, structured answers only", "模型：不可用，仅提供结构化回答"),
    ("محسوبة من النظام", "Calculated by the system", "由系统计算"),
    ("نص النموذج، غير مؤكد", "Model text, unverified", "模型文字，未经核实"),
    ("راجع المصدر قبل الاعتماد على نص النموذج.", "Check the source before relying on model text.", "采用模型文字前请先核对来源。"),
    ("حالة: النموذج محمّل", "Status: model loaded", "状态：模型已加载"),
    ("حالة: النموذج نائم، يُحمَّل عند أول سؤال", "Status: model asleep, loads on the first question", "状态：模型休眠，首次提问时加载"),
    ("حالة: النموذج غير متاح", "Status: model unavailable", "状态：模型不可用"),
    ("ينام بعد 3 دقائق", "sleeps after 3 minutes", "3 分钟后休眠"),
    ("بدون إنترنت", "no internet", "无需联网"),
)


def catalogs() -> tuple[dict[str, str], dict[str, str]]:
    return {a: e for a, e, _ in TRIPLES}, {a: z for a, _, z in TRIPLES}
