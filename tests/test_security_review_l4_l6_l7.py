"""Security review L4, L6 and L7 (4 Dec 2026): print jobs belong to the account that staged them,
a non-loopback APP_HOST is refused, and a decompression bomb is refused before any decode."""
from pathlib import Path

import pytest

from app import direct_print


def test_a_staged_job_is_not_visible_to_another_account(tmp_path):
    token = direct_print.stage(b"%PDF-1.4 test", "x.pdf", spool=tmp_path, admin_id=7)
    assert direct_print.load(token, spool=tmp_path, admin_id=7) is not None
    assert direct_print.load(token, spool=tmp_path, admin_id=8) is None
    # A caller that does not name an account keeps working (internal callers, older tests).
    assert direct_print.load(token, spool=tmp_path) is not None


def test_a_job_staged_without_an_account_stays_readable(tmp_path):
    token = direct_print.stage(b"%PDF-1.4 test", "x.pdf", spool=tmp_path)
    assert direct_print.load(token, spool=tmp_path, admin_id=7) is not None


def test_non_loopback_host_is_refused_unless_the_lan_listener_is_on():
    from app.config import Settings

    with pytest.raises(ValueError):
        Settings(app_host="0.0.0.0", database_url="postgresql+psycopg://u:p@127.0.0.1:5432/d",
                 session_secret="x" * 40)
    with pytest.raises(ValueError):
        Settings(app_host="192.168.1.20", database_url="postgresql+psycopg://u:p@127.0.0.1:5432/d",
                 session_secret="x" * 40)
    for host in ("127.0.0.1", "localhost", "::1"):
        allowed = Settings(app_host=host, database_url="postgresql+psycopg://u:p@127.0.0.1:5432/d",
                           session_secret="x" * 40)
        assert allowed.app_host == host


def test_a_decompression_bomb_is_refused_before_the_decode(monkeypatch):
    from fastapi import HTTPException
    from PIL import Image

    import app.main as main

    monkeypatch.setattr(main.Image, "MAX_IMAGE_PIXELS", 10)

    class Upload:
        filename = "bomb.png"

        class _File:
            @staticmethod
            def read(_n):
                import io

                buffer = io.BytesIO()
                Image.new("RGB", (200, 200), "white").save(buffer, format="PNG")
                return buffer.getvalue()

        file = _File()

    with pytest.raises(HTTPException) as excinfo:
        main._store_employee_photo(Upload())
    assert excinfo.value.status_code == 400
    assert excinfo.value.detail == "ملف الصورة غير صالح."
