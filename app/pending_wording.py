"""Labels that are waiting for Mo's approval.

Mo approves new wording himself; nothing here counts as approved. Each label lives in exactly one place so the
approved text replaces it in a single edit, and no template or route inlines it. When Main relays his word, change
the three values below and delete the entry from this module's list of pending items.

The rule for this module: a label is here only because a screen cannot work without a name for something Mo asked
to show. It is never a place to park wording that was approved.
"""

PENDING_LABELS = {
    # Decision 3 (clearance shows the calculated net). Waiting for Mo.
    'clearance_calculated_net': {
        'ar': 'صافي المستحقات المحسوب',
        'en': 'Calculated net dues',
        'zh': '计算出的应付净额',
    },
}


def pending_label(key: str, language: str) -> str:
    labels = PENDING_LABELS[key]
    return labels.get(language) or labels['ar']
