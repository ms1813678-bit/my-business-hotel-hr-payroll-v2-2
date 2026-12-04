"""A PowerShell file that holds anything outside ASCII must carry a UTF-8 BOM.

Windows PowerShell 5.1 reads a .ps1 with no byte-order mark as ANSI, so every
non-ASCII byte is misread. Some of those bytes land as quote characters, which
breaks the string, then the hash literal, then the whole script: that is exactly
how scripts/windows/setup.ps1 stopped parsing in the install job of run
47253868909, after its Arabic failure sentences went in.

The console half matters too: the sentences exist for a person to read, and a
Windows console defaults to its OEM code page, which turns Arabic into noise even
once the file parses. So a script that prints Arabic must also switch the console
to UTF-8.
"""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BOM = b"\xef\xbb\xbf"


def _powershell_files():
    return sorted(path for path in ROOT.rglob("*.ps1") if ".git" not in path.parts)


def _has_non_ascii(path):
    try:
        path.read_bytes().decode("ascii")
    except UnicodeDecodeError:
        return True
    return False


@pytest.mark.parametrize("path", _powershell_files(), ids=lambda path: str(path.relative_to(ROOT)))
def test_a_powershell_file_with_non_ascii_text_starts_with_a_utf8_bom(path):
    if not _has_non_ascii(path):
        return  # pure ASCII is read the same way in every code page
    assert path.read_bytes().startswith(BOM), (
        f"{path.relative_to(ROOT)} holds text outside ASCII but has no UTF-8 byte-order mark. "
        "Windows PowerShell 5.1 reads a BOM-less file as ANSI and mangles it: bytes land as "
        "quote characters and the script stops parsing. Save it as UTF-8 with BOM."
    )


def test_the_setup_script_switches_the_console_to_utf8():
    """It prints the Arabic failure sentences; a default console shows them as noise."""
    text = (ROOT / "scripts" / "windows" / "setup.ps1").read_text(encoding="utf-8-sig")
    assert "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8" in text


def test_the_setup_script_parses_when_powershell_is_available():
    shell = shutil.which("pwsh") or shutil.which("powershell")
    if shell is None:
        pytest.skip("no PowerShell on this machine; the BOM test above is the guard here")
    script = ROOT / "scripts" / "windows" / "setup.ps1"
    check = (
        "$errors = $null; "
        f"[System.Management.Automation.Language.Parser]::ParseFile('{script}', [ref]$null, [ref]$errors) | Out-Null; "
        "if ($errors.Count -gt 0) { $errors | ForEach-Object { Write-Output $_.Message }; exit 1 }"
    )
    result = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", check],
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
