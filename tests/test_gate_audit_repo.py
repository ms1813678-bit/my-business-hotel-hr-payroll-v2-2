"""The reverse call-graph audit: every route that can reach the exclusive gate must declare it.

Main's analyzer (scripts/gate_audit.py, 10 Dec 2026) walks UP from take_exclusive_credential_gate, which is the only
direction that catches a route reaching the gate through a function referenced as an argument
(`bounded_workbook_operation(leave_write_guard)`) or through a helper nested beside it in a router factory. A forward
sweep missed `POST /leave/month-review/earning/{c}/{e}/review` and the screen answered 500.

The count is pinned so a route that stops being detected fails here too, not only a new undeclared one.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from gate_audit import audit  # noqa: E402


def test_no_route_reaches_the_exclusive_gate_without_declaring_it():
    rows = audit(ROOT)
    undeclared = [f"{row['method']} {row['route']} ({row['path']}:{row['line']}, via {row['via']})"
                  for row in rows if not row["declared"]]
    assert undeclared == [], "routes reach the exclusive credential gate without declaring it: " + "; ".join(undeclared)


def test_the_audit_sees_the_routes_it_is_meant_to_see():
    """A scan that finds nothing passes the first test forever; this pins what it found at this head."""
    rows = audit(ROOT)
    assert len(rows) == 63, f"the audit now sees {len(rows)} gate-reaching routes"
    assert sum(1 for row in rows if row["declared"]) == 63
