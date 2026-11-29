"""Print the page counts that prove the logo does not add printed pages (needs LibreOffice).

Run from the repo root with the same DATABASE_URL/SESSION_SECRET as the tests:
    python -m scripts.verify_office_logo
It renders, through `soffice --headless --convert-to pdf`, synthetic G8F data only:
  - job_application.docx filled, with and without the logo template  (must both be 1 page)
  - the custom report .xlsx with no logo, XLSX_LOGO_MODE "in_table" (V1) and "outside" (V2)
Exit code 1 when a count differs from its logo-less baseline.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]


def pages(blob: bytes, suffix: str) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / f"f{suffix}"
        src.write_bytes(blob)
        subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", tmp, str(src)],
                       check=True, capture_output=True, timeout=120)
        info = subprocess.run(["pdfinfo", str(Path(tmp) / "f.pdf")], check=True, capture_output=True, text=True).stdout
    return int(next(line for line in info.splitlines() if line.startswith("Pages:")).split()[1])


def application_counts() -> dict[str, int]:
    from app.job_application import TEMPLATE_PATH, dummy_data, render_docx
    import zipfile
    from io import BytesIO

    now = render_docx(dummy_data())
    # the same template without the logo: drop the first body paragraph (the logo paragraph)
    source = zipfile.ZipFile(BytesIO(TEMPLATE_PATH.read_bytes()))
    out = BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            data = source.read(info.filename)
            if info.filename == "word/document.xml":
                xml = data.decode("utf-8")
                start = xml.index("<w:body>") + len("<w:body>")
                end = xml.index("</w:p>", start) + len("</w:p>")
                xml = xml[:start] + xml[end:]
                data = xml.encode("utf-8")
            target.writestr(info, data)
    tmp = Path(tempfile.mkdtemp()) / "nologo.docx"
    tmp.write_bytes(out.getvalue())
    return {"application_no_logo": pages(render_docx(dummy_data(), tmp), ".docx"),
            "application_with_logo": pages(now, ".docx")}


def custom_xlsx_counts() -> dict[str, int]:
    import app.print_layout as pl
    import app.report_builder as rb
    from test_g8f_print_logo_office import _factory

    def build(fields) -> bytes:
        engine, factory = _factory()
        with factory() as db:
            selection = rb.ReportSelection()
            selection.report_type = "payroll"
            selection.period_choice = "custom"
            selection.start_date = date(2026, 11, 1)
            selection.end_date = date(2026, 11, 30)
            selection.fields = fields
            return rb.build_custom_workbook(db, selection, language="ar")

    counts = {}
    saved_url, saved_mode = pl.PRINT_LOGO_URL, pl.XLSX_LOGO_MODE
    sets = {"2col": ["emp_name", "pay_net"], "5col": ["emp_name", "emp_code", "emp_department", "pay_basic", "pay_net"]}
    try:
        for name, fields in sets.items():
            pl.PRINT_LOGO_URL = None
            counts[f"xlsx_{name}_no_logo"] = pages(build(fields), ".xlsx")
            pl.PRINT_LOGO_URL = saved_url
            for label, mode in (("V1_in_table", "in_table"), ("V2_outside", "outside")):
                pl.XLSX_LOGO_MODE = mode
                counts[f"xlsx_{name}_{label}"] = pages(build(fields), ".xlsx")
    finally:
        pl.PRINT_LOGO_URL, pl.XLSX_LOGO_MODE = saved_url, saved_mode
    return counts


def main() -> int:
    counts = {**application_counts(), **custom_xlsx_counts()}
    for key, value in counts.items():
        print(f"{key}: {value}")
    ok = counts["application_with_logo"] == counts["application_no_logo"] and all(
        counts[f"xlsx_{n}_{v}"] == counts[f"xlsx_{n}_no_logo"] for n in ("2col", "5col") for v in ("V1_in_table", "V2_outside"))
    print("OK: the logo adds no printed page" if ok else "FAIL: a page count changed")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
