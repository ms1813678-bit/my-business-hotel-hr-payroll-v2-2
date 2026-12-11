"""What the installer ships, pinned by name.

The installer is an explicit allowlist, so a development file reaches the hotel only if somebody adds it there. That is
the right shape and it is also the shape that drifts: one added line and SESSION-STATE.md - which lists the open
defects in risk order - travels to the customer. This test reads the installer and pins what it ships, so a change to
the list is a decision written here, not a side effect (11 Dec 2026).
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
INSTALLER = ROOT / 'installer' / 'MYBusinessHotelHR.iss'

# Pinned by name: the top-level entries the installer copies. A new one has to be added here on purpose.
PINNED_SHIPPED = {
    'app', 'alembic', 'scripts', 'docs',
    'alembic.ini', 'pyproject.toml', 'requirements.lock', '.env.example', 'README.md', 'USER_GUIDE.md',
}

# Never shipped, each for its own reason. A name here failing to appear in the installer is not a failure: the point is
# that the installer must not copy it.
NEVER_SHIPPED = {
    'SESSION-STATE.md': 'the open-defect list: it names what is still broken, and it must not reach the customer',
    'tests': 'development tests',
    '.github': 'continuous integration',
    'CLAUDE.md': 'agent instructions',
    'AGENTS.md': 'agent instructions',
}


def shipped_entries() -> set[str]:
    source = INSTALLER.read_text(encoding='utf-8')
    entries = set()
    for line in source.splitlines():
        match = re.match(r'Source:\s*"\{#SourceRoot\}\\([^"*\\]+)(\\\*)?"', line)
        if match:
            entries.add(match.group(1))
    return entries


def test_the_installer_ships_exactly_the_pinned_list():
    shipped = shipped_entries()
    assert shipped, 'the installer scan found nothing, so the scan is broken, not the installer'
    added = sorted(shipped - PINNED_SHIPPED)
    removed = sorted(PINNED_SHIPPED - shipped)
    assert not added, 'these entries are now shipped to the hotel and are not pinned: ' + ', '.join(added)
    assert not removed, 'these pinned entries are no longer shipped: ' + ', '.join(removed)


def test_no_development_file_is_shipped():
    shipped = shipped_entries()
    leaks = sorted(name for name in NEVER_SHIPPED if name in shipped)
    assert not leaks, 'these must not reach the customer: ' + '; '.join(
        f'{name} ({NEVER_SHIPPED[name]})' for name in leaks)


def test_the_developer_scripts_are_excluded_from_the_shipped_scripts_folder():
    """`scripts/` ships as a folder, so the gate, its selftest and the AST tool would travel with it. They are
    development tooling: the installer names them in the Excludes list."""
    source = INSTALLER.read_text(encoding='utf-8')
    line = next((l for l in source.splitlines() if 'SourceRoot}\\scripts\\*' in l), '')
    assert line, 'the scripts entry is gone from the installer'
    excluded = line.split('Excludes:', 1)[1].split(';', 1)[0] if 'Excludes:' in line else ''
    for name in ('pre_push_check.sh', 'pre_push_check_selftest.sh', 'error_codes_ast.py',
                 'windows_install_proof.py'):
        assert name in excluded, f'{name} ships with the installer: add it to the scripts Excludes list'


def test_the_verification_probe_is_not_shipped():
    """`windows_install_proof.py` is a CI probe, not part of the product: its marker mode writes a real employee row
    (`CI-MARKER-1`) into whatever database it runs against, and on the hotel laptop that database is real. The CI job
    copies it into the installed folder for its own run; the package must not carry it (Main, 11 Dec 2026)."""
    source = INSTALLER.read_text(encoding='utf-8')
    line = next((l for l in source.splitlines() if 'SourceRoot}\\scripts\\*' in l), '')
    assert line, 'the scripts entry is gone from the installer'
    excluded = line.split('Excludes:', 1)[1].split(';', 1)[0] if 'Excludes:' in line else ''
    assert 'windows_install_proof.py' in excluded, (
        'the verification probe would ship to the hotel; it writes a marker employee row into the real database')
