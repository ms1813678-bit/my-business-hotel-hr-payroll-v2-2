"""The six wired leave screens are reachable from the employee workbench.

Read-only wiring guard: template placement, approved Arabic labels with their
EN/ZH entries, target routes registered and pinned in the golden matrix, and
the system-admin gate holding for every other role.
"""
import json
import os
import re
import sys

import pytest

HERE = os.path.dirname(__file__)
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from _route_matrix import all_rows  # noqa: E402

from app.i18n import _translate_value  # noqa: E402
from tests.test_leave_exact_adjustment import adjustment_store  # noqa: E402,F401
from tests.test_leave_precision_migration import precision_schema  # noqa: E402,F401
from tests.test_leave_workbench_routes import workbench_client  # noqa: E402,F401

TEMPLATE = os.path.join(ROOT, "app", "templates", "leave_workbench.html")

# href fragment as authored in the template -> approved label, EN, ZH
LINKS = {
    "/leave/month-preview": ("معاينة الأرصدة الشهرية", "Monthly balances preview", "月度余额预览"),
    "/leave/late-year-preservation": ("مراجعة رصيد أواخر السنة", "Review late-year balance", "年末余额审核"),
    "/leave/legacy-import": ("استيراد سجل إجازات قديم", "Legacy leave register import", "旧休假登记导入"),
    "/leave/adjustment/{{ employee.id }}": ("تعديل رصيد إجازات يدوي", "Manual leave balance adjustment", "手动调整休假余额"),
    "/leave/carry-grant/{{ selection }}": ("منح رصيد مرحّل", "Grant carried balance", "授予结转余额"),
    "/leave/termination-evidence/{{ latest_selection }}": ("أدلة إجازات إنهاء الخدمة", "Termination leave evidence", "离职休假凭据"),
}

ROUTES = (
    "GET /leave/month-preview",
    "GET /leave/late-year-preservation",
    "GET /leave/legacy-import",
    "GET /leave/adjustment/{employee_id}",
    "GET /leave/carry-grant/{selection_id}",
    "GET /leave/termination-evidence/{selection_id}",
)

ADMIN_ROW = ("/leave/month-preview", "/leave/late-year-preservation", "/leave/legacy-import")
ADMIN_LABELS = ("معاينة الأرصدة الشهرية", "مراجعة رصيد أواخر السنة",
                "استيراد سجل إجازات قديم", "تعديل رصيد إجازات يدوي")


def _template_text():
    with open(TEMPLATE, encoding="utf-8") as handle:
        return handle.read()


def _block(text, opener):
    """Body of the first Jinja if-block opened by ``opener`` (nesting aware)."""
    start = text.index(opener) + len(opener)
    depth = 0
    for match in re.finditer(r"{%\s*(if|endif|for|endfor)\b", text[start:]):
        tag = match.group(1)
        if tag in ("if", "for"):
            depth += 1
        elif tag == "endif" and depth == 0:
            return text[start:start + match.start()]
        elif tag in ("endif", "endfor"):
            depth -= 1
    raise AssertionError(f"unterminated block: {opener}")


def test_every_link_is_wired_with_its_approved_label():
    text = _template_text()
    for href, (label, _en, _zh) in LINKS.items():
        assert text.count(f'href="{href}"') == 1, href
        assert re.search(r'href="%s"[^>]*>%s<' % (re.escape(href), re.escape(label)), text), href


def test_links_sit_inside_the_system_admin_blocks():
    text = _template_text()
    general = _block(text, "{% if role in ['system_admin','finance'] %}")
    for href in ADMIN_ROW:
        assert href in general, href
    employee = _block(text, "{% if employee and role in ['system_admin','finance'] %}")
    assert "/leave/adjustment/{{ employee.id }}" in employee
    annual = _block(text, "{% for selection,month in annual_selections %}")
    assert "/leave/carry-grant/{{ selection }}" in annual
    # The termination evidence link is outside the loop: it follows the latest completed source, not each selection.
    assert "/leave/termination-evidence/{{ latest_selection }}" in employee


def test_link_targets_are_registered_and_pinned_in_the_golden_matrix():
    by_key = {f"{row['method']} {row['path']}": row for row in all_rows(os.path.join(ROOT, "app"))}
    with open(os.path.join(HERE, "golden_route_guards.json"), encoding="utf-8") as handle:
        golden = json.load(handle)
    for key in ROUTES:
        assert key in by_key, key
        assert golden.get(key) == ["require_staff_write"], (key, golden.get(key))


@pytest.mark.parametrize("language", ["en", "zh"])
def test_approved_labels_have_their_localized_entry(language):
    for href, (label, en, zh) in LINKS.items():
        assert _translate_value(label, language) == (en if language == "en" else zh), href


def _page(client, employee_id, identity, role=None, language=None):
    identity.role = role or identity.role
    if language is not None:
        client.cookies.set("my_hr_language", language)
    page = client.get("/leave/workbench", params={"employee_id": employee_id,
        "period_start": "2026-01-01", "period_end": "2026-01-31"})
    assert page.status_code == 200
    return page


@pytest.mark.parametrize("role", ["system_admin", "assistant_manager", "finance"])
def test_hr_and_finance_get_the_admin_screen_links(workbench_client, role):
    """Item 25: finance has the HR write set, so the admin links show for finance too."""
    client, employee_id, identity = workbench_client
    page = _page(client, employee_id, identity, role=role)
    present = [href for href in ADMIN_ROW + (f"/leave/adjustment/{employee_id}",) if f'href="{href}"' in page.text]
    if role in ("system_admin", "finance"):
        assert present == list(ADMIN_ROW) + [f"/leave/adjustment/{employee_id}"]
        for label in ADMIN_LABELS:
            assert label in page.text
    else:
        assert present == [], (role, present)
        for label in ADMIN_LABELS:
            assert label not in page.text


@pytest.mark.parametrize("language,expected", [("en", "Monthly balances preview"), ("zh", "月度余额预览")])
def test_admin_links_render_localized(workbench_client, language, expected):
    client, employee_id, identity = workbench_client
    page = _page(client, employee_id, identity, role="system_admin", language=language)
    content = page.text.split('<main class="content">')[1].split("<footer>")[0]
    assert expected in content
    assert re.search(r"[\u0600-\u06ff]", content) is None, re.findall(r"[^<>]*[\u0600-\u06ff][^<>]*", content)
