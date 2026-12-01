"""The backup page's passphrase fields use the same minimum as the server rule."""
import re

from app.backup_crypto import MIN_PASSPHRASE_LENGTH
from tests.test_backup_routes import backup_client, login  # noqa: F401


def test_new_and_confirm_fields_use_min_passphrase_length(backup_client):
    login(backup_client)
    html = backup_client.get("/settings/backup").text
    lengths = re.findall(r'name="(?:new|confirm)_passphrase"[^>]*minlength="(\d+)"', html)
    assert lengths == [str(MIN_PASSPHRASE_LENGTH)] * 2 and MIN_PASSPHRASE_LENGTH == 12
