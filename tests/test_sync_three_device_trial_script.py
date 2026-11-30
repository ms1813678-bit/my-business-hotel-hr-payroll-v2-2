"""Guards for the CI-only three-device trial (scripts/sync_three_device_trial.py and its workflow). The trial itself needs
PostgreSQL processes and runs in CI; these tests only pin what must never drift."""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "sync-three-device-trial.yml"
SCRIPT = ROOT / "scripts" / "sync_three_device_trial.py"


def test_workflow_runs_only_on_the_trial_branch_and_reads_only():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert re.search(r"^on:\n  push:\n    branches:\n      - ci-sync-trial\n", text, re.M)
    assert "pull_request" not in text and "schedule" not in text and "workflow_dispatch" not in text
    assert "contents: read" in text and "write" not in text.split("permissions:")[1].split("jobs:")[0]
    assert "persist-credentials: false" in text
    assert text.count("runs-on:") == 2 and "windows-2022" in text and "ubuntu-24.04" in text
    assert "self-hosted" not in text


def test_script_parses_and_touches_no_real_data_or_the_network():
    source = SCRIPT.read_text(encoding="utf-8")
    ast.parse(source)
    for forbidden in ("api.github.com", "smtp", "requests.", "boto", "ngrok"):
        assert forbidden not in source
    assert "127.0.0.1" in source and "SYNC_LAN_ENABLED" in source
    # the firewall step must run only when asked, only on Windows, and always remove its rule
    assert "--firewall-check" in source and 'os.name != "nt"' in source and "delete" in source
