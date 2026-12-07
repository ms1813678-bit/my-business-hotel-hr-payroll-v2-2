"""Batch 47 F: the attendance upload has its own limit constant and the refusal names the real limit."""
from io import BytesIO

import pytest
from fastapi import HTTPException

from app import main as app_main


class _Upload:
    def __init__(self, data, filename="attendance.xlsx"):
        self.filename = filename
        self.file = BytesIO(data)


def test_the_limit_is_its_own_constant():
    assert app_main.ATTENDANCE_UPLOAD_MAX_BYTES == 5 * 1024 * 1024


def test_an_upload_at_the_limit_is_accepted():
    exact = b"a" * app_main.ATTENDANCE_UPLOAD_MAX_BYTES
    assert app_main._read_attendance_upload(_Upload(exact)) == exact


def test_an_upload_over_the_limit_is_refused_with_the_real_limit():
    over = _Upload(b"a" * (app_main.ATTENDANCE_UPLOAD_MAX_BYTES + 1))
    with pytest.raises(HTTPException) as caught:
        app_main._read_attendance_upload(over)
    assert caught.value.status_code == 413
    assert "5 ميجابايت" in caught.value.detail
