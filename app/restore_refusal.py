"""Which reason refused a restore, as a page code.

The restore route caught everything as `?error=restore`, so the screen showed one sentence - "the restore failed, check
the log" - for a damaged archive, a digest that no longer matches, a missing file and an archive from another format.
The sentence that says what to do ("choose another backup") never reached the person at the desk (Main, 11 Dec 2026).
The mapping lives here, apart from the route, so it can be read and tested without the application.
"""
from app.backup_workflow import DAMAGED_ARCHIVE_MESSAGE

RESTORE_REFUSAL_CODES = {
    'The selected backup file does not exist.': 'restore_missing',
    'The backup archive hash does not match its saved record.': 'restore_digest',
    'Unsupported backup format version.': 'restore_version',
    DAMAGED_ARCHIVE_MESSAGE: 'restore_damaged',
}


def restore_refusal_code(exc) -> str | None:
    """The page code for a refused restore, or None when the reason is not one of these four."""
    message = str(exc).strip()
    if message in RESTORE_REFUSAL_CODES:
        return RESTORE_REFUSAL_CODES[message]
    if message.startswith('Backup archive integrity check failed'):
        return 'restore_damaged'
    return None
