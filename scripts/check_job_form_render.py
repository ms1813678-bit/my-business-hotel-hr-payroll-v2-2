"""Render proof for the printable job application form (item 11).

Converts the blank form in each language to PDF with LibreOffice, asserts it
is exactly ONE page, renders a PNG and measures the free space under the last
ink so a font or row change that nearly overflows is caught. Needs soffice,
pdfinfo and pdftoppm on PATH (developer machines only, not the hotel laptop).
Usage: python -m scripts.check_job_form_render OUTDIR
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from app.forms_job_application import build_blank_form
from app.forms_job_application import LANGUAGES

MIN_FREE_BOTTOM_FRACTION = 0.07  # includes the 1 cm bottom margin (3.4%); leaves about 1 cm spare for Word vs LibreOffice font differences


def main(outdir: str) -> int:
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    profile = tempfile.mkdtemp()
    ok = True
    for lang in LANGUAGES:
        docx = out / f"job_form_{lang}.docx"
        docx.write_bytes(build_blank_form(lang))
        subprocess.run(["soffice", "--headless", f"-env:UserInstallation=file://{profile}", "--convert-to", "pdf",
                        "--outdir", str(out), str(docx)], check=True, capture_output=True)
        pdf = docx.with_suffix(".pdf")
        info = subprocess.run(["pdfinfo", str(pdf)], check=True, capture_output=True, text=True).stdout
        pages = int(next(l for l in info.splitlines() if l.startswith("Pages:")).split()[1])
        subprocess.run(["pdftoppm", "-r", "60", "-png", "-singlefile", str(pdf), str(out / f"job_form_{lang}")], check=True)
        from PIL import Image
        img = Image.open(out / f"job_form_{lang}.png").convert("L")
        w, h = img.size
        px = img.load()
        last = max((y for y in range(h) if any(px[x, y] < 200 for x in range(0, w, 2))), default=0)
        free = 1 - (last + 1) / h
        status = "OK" if pages == 1 and free >= MIN_FREE_BOTTOM_FRACTION else "FAIL"
        ok &= status == "OK"
        print(f"{lang}: pages={pages} free_bottom={free:.1%} {status}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/job_form_proof"))
