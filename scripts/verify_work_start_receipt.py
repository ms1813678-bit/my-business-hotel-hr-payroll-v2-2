"""Fill work_start_receipt.docx with synthetic data and check what a printer would get (needs LibreOffice).

    python -m scripts.verify_work_start_receipt
Checks: exactly 2 pages (Arabic front, Chinese back), the hotel logo on each page, and every filled value and
fixed wording of both sheets present in the printed text. Exit code 1 on any miss. Synthetic data only.
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _tokens(pdf: Path, page: int) -> set[str]:
    """Letters of each printed word, sorted: tolerates visual-order and lam-alef ligature extraction."""
    raw = subprocess.run(["pdftotext", "-f", str(page), "-l", str(page), str(pdf), "-"],
                         check=True, capture_output=True, text=True).stdout
    raw = unicodedata.normalize("NFKC", raw)
    raw = re.sub(r"[\u202a-\u202e\u200e\u200f]", " ", raw)
    return {"".join(sorted(t)) for t in re.split(r"[\s:\-]+", raw) if t}


def main() -> int:
    from app.forms_print import receipt_sheets
    from app.forms_receipt import WorkStartReceiptData, render_receipt_docx

    data = WorkStartReceiptData("2026-01-01", "موظف G8F", "وظيفة G8F", "00000000000000", "2026-01-02")
    problems = []
    with tempfile.TemporaryDirectory() as tmp:
        docx = Path(tmp) / "receipt.docx"
        docx.write_bytes(render_receipt_docx(data))
        subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", tmp, str(docx)],
                       check=True, capture_output=True, timeout=120)
        pdf = Path(tmp) / "receipt.pdf"
        info = subprocess.run(["pdfinfo", str(pdf)], check=True, capture_output=True, text=True).stdout
        pages = int(next(line for line in info.splitlines() if line.startswith("Pages:")).split()[1])
        print("pages:", pages)
        if pages != 2:
            problems.append(f"expected 2 pages, got {pages}")
        images = subprocess.run(["pdfimages", "-list", str(pdf)], check=True, capture_output=True, text=True).stdout
        per_page = {}
        for line in images.splitlines()[2:]:
            parts = line.split()
            if len(parts) > 2 and parts[2] == "image":
                per_page[int(parts[0])] = per_page.get(int(parts[0]), 0) + 1
        print("logo images per page:", per_page)
        for page in (1, 2):
            if per_page.get(page, 0) != 1:
                problems.append(f"page {page} should carry exactly one logo image")
        for page, sheet in zip((1, 2), receipt_sheets(data)):
            tokens = _tokens(pdf, page)
            needed = [sheet.hotel, sheet.title, *[v for _, v in sheet.fields], *[l for l, _ in sheet.fields],
                      *sheet.signatures]
            for item in needed:
                words = [w for w in re.split(r"[\s:\-]+", unicodedata.normalize("NFKC", item)) if w]
                if not all("".join(sorted(w)) in tokens for w in words):
                    problems.append(f"page {page}: missing {item!r}")
    for problem in problems:
        print("FAIL:", problem)
    print("OK: 2 pages, one logo and the full wording on each" if not problems else "FAILED")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
