"""A mid-month last working day must not make the evidence read refuse: the decision page evaluates release at end+1."""
from datetime import timedelta

from app.leave_termination_decision import RELEASE_DAYS_AFTER_END
from app.leave_termination_evidence import read_termination_evidence
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_termination_evidence import setup


def test_mid_month_end_with_the_decision_pages_release_date_is_readable(history_context):
    db, e, args = setup(history_context)
    end = args['end_work_date']
    assert end.day == 15
    args = {**args, 'release_evaluated_on': end + timedelta(days=RELEASE_DAYS_AFTER_END)}
    result = read_termination_evidence(db, **args)
    assert result.under_six_months is True
