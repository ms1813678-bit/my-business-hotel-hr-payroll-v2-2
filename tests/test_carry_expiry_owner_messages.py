"""The manager reads an owner sentence for a refusal, never the engine's English text.

Main, 9 Dec 2026: POST /review answered one blanket 400 for every refusal, so the manager could not tell which check
failed, and the sentence was the same when nothing was wrong. The engine's own messages are English and written for a
developer, so they are mapped to Arabic sentences here and the raw text goes to the log.

Scope: this proves the mapping, not the route. The route calls owner_message() in one place; a route-level test needs the
full carry-expiry HTTP acceptance run (tests/test_carry_expiry_http_pg.py) and is not written yet.
"""
import re

import pytest

from app.leave_carry_expiry_messages import OWNER_MESSAGES, owner_message

ENGINE_REFUSALS = [
    'Grant has no recorded window end; needs HR review.',
    'Unallocated register usage could already consume this grant; reviewed source allocation required before expiry exclusion.',
    'Complete employed-month usage coverage required through grant expiry.',
    'Grant already has a recorded exclusion.',
    'Grant remains available; no early expiry or presumed erasure.',
    'No positive unconsumed expired grant remains to exclude.',
    'Unallocated later ledger may consume this grant; separate reviewed reconciliation required.',
    'Annual grant cash proof missing.',
    'Current confirmed opening lineage required.',
    'Expired grant usage evidence changed.',
    'Relevant usage attribution changed.',
    'Grant-window monthly usage source changed.',
    'Unsupported grant recorded source version.',
    'Actual own employee/type grant required.',
    'Explicit expired grant, current review date and bounded reason required.',
    'Clean expiry review transaction required.',
    'Bounded canonical usage evidence required.',
    'Attribution review scope exceeded.',
    'Expired grant usage exceeds bounded scope.',
]


@pytest.mark.parametrize("engine_text", ENGINE_REFUSALS)
def test_every_known_refusal_has_an_owner_sentence(engine_text):
    owner, raw = owner_message(ValueError(engine_text))
    assert owner == OWNER_MESSAGES[engine_text] and raw == engine_text


@pytest.mark.parametrize("engine_text", ENGINE_REFUSALS)
def test_the_owner_sentence_carries_no_english_words(engine_text):
    """Each page is pure in its language (Mo): an Arabic screen may not carry the engine's English sentence."""
    owner = OWNER_MESSAGES[engine_text]
    # "HR" is the one Latin abbreviation the Arabic screens already use («محتاجة مراجعة HR»); nothing else may appear.
    assert not re.search(r"[A-Za-z]{2,}", owner.replace("HR", "")), owner


def test_a_refusal_nobody_mapped_keeps_the_blanket_sentence_and_its_text_goes_to_the_log():
    owner, raw = owner_message(ValueError('Some new engine refusal.'))
    assert owner is None and raw == 'Some new engine refusal.'


def test_a_refusal_with_no_text_is_not_treated_as_mapped():
    assert owner_message(ValueError()) == (None, '')
