"""A rest day with a fingerprint punch is a rest day, and the review decisions can act on it.

The ordinary case: the shift schedule says OFF for Friday and the fingerprint file carries a punch that Friday. The
reconciliation writes the day for review, and every rest-day decision then refused it with "The rest-day decisions
apply to a rest day only." - so five days a month could never be resolved, the month never approved, and no payroll ran
(Claude/ChatGPT review, 11 Dec 2026).

The cause was not a missing marker on the row: the reconciliation wrote its notes as a plain sentence while every
reader parsed JSON, so the reader saw an empty payload for every such row. The writer now carries the schedule's own
answer as one token beside the readable sentence, the reader understands both shapes, and a row written before the
token existed stays unknown - never a work day, never a rest day - and asks for the missing source.
"""
import pytest

from app.attendance_workflow import SCHEDULE_CELL_PREFIX, _notes_with_schedule
from app.department_mismatch_review import (
    LEAVE,
    REST,
    UNKNOWN,
    WORK,
    notes_payload,
    rest_day_decisions_apply,
    rest_day_state,
)
from app.main import _attendance_notes_display

LEGACY = "fingerprint_shift_inference_missing"


def test_the_writer_keeps_the_sentence_and_carries_the_schedule_answer():
    notes = _notes_with_schedule([LEGACY], "OFF")
    assert LEGACY in notes and SCHEDULE_CELL_PREFIX + "OFF" in notes
    assert _notes_with_schedule([], None) is None


def test_a_day_the_schedule_calls_off_is_a_rest_day_the_decisions_apply_to():
    payload = notes_payload(_notes_with_schedule([LEGACY], "OFF"))
    assert rest_day_state(payload=payload) == REST
    assert rest_day_decisions_apply(payload=payload) is True


def test_a_day_the_schedule_calls_leave_is_a_leave_day_and_not_a_rest_day():
    payload = notes_payload(_notes_with_schedule([LEGACY], "A"))
    assert rest_day_state(payload=payload) == LEAVE
    assert rest_day_decisions_apply(payload=payload) is False


def test_a_row_written_before_the_token_is_unknown_not_a_work_day():
    payload = notes_payload(LEGACY)
    assert rest_day_state(payload=payload) == UNKNOWN
    assert rest_day_decisions_apply(payload=payload) is False


def test_the_json_payload_the_mismatch_review_writes_still_reads_the_same():
    assert rest_day_state(payload=notes_payload('{"code": "W"}')) == REST
    assert rest_day_state(payload=notes_payload('{"code": "P"}')) == WORK
    assert notes_payload("") == {}


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_the_screen_prints_the_schedule_answer_in_words_not_the_token(language):
    shown = _attendance_notes_display(_notes_with_schedule([LEGACY], "OFF"), language)
    assert SCHEDULE_CELL_PREFIX not in shown and "OFF" not in shown
    assert LEGACY not in shown, 'the review screen must print the reason, not the code' 
