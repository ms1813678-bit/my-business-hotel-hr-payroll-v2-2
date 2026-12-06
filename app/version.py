"""The running application version, in one place.

pyproject.toml carries the same number for packaging and installer/MYBusinessHotelHR.iss carries it for the setup
file; a test keeps all three equal (tests/test_backup_installation_identity.py). The backup manifest records it so a
restore can refuse an archive made by a newer program than the one running (Main, 6 Dec 2026, batch 45 item 49).
"""

APP_VERSION = "2.2.0"
