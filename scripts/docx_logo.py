"""Put the transparent hotel logo into the Word form templates (idempotent).

Run from the repo root:  python -m scripts.docx_logo
- clearance.docx already carried an opaque, white-backed logo picture (word/media/image1.png).
  Its bytes are replaced by the transparent logo drawing, the frame gets the drawing's aspect
  ratio, and the soft-edge effect (which would blur the drawing) is removed.
The job application form is no longer a template: app/forms_job_application.py builds it and adds its own logo.
The check that proves the clearance logo is in place is tests/test_g8f_print_logo_everywhere.py.
"""
from __future__ import annotations

import sys
import zipfile
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOGO = ROOT / "app" / "static" / "hotel-logo-transparent.png"
FORMS = ROOT / "app" / "templates" / "forms"
HEIGHT_EMU = 468000  # 1.3 cm: keeps the one-page form on one page
REL_ID = "rIdHotelLogo"
MARK = 'name="HotelLogo"'


def _size(png: bytes) -> tuple[int, int]:
    return int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")


def _rewrite(path: Path, edit) -> None:
    source = zipfile.ZipFile(BytesIO(path.read_bytes()))
    parts = {info.filename: (info, source.read(info.filename)) for info in source.infolist()}
    parts = edit(parts)
    out = BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for name, (info, data) in parts.items():
            target.writestr(info if info is not None else zipfile.ZipInfo(name, (2026, 11, 29, 0, 0, 0)), data)
    path.write_bytes(out.getvalue())


def _clearance(parts):
    png = LOGO.read_bytes()
    w, h = _size(png)
    cy = 830580
    cx = round(cy * w / h)
    info, _ = parts["word/media/image1.png"]
    parts["word/media/image1.png"] = (info, png)
    info, doc = parts["word/document.xml"]
    xml = doc.decode("utf-8")
    if MARK not in xml:
        # The template was rebuilt from Word at some point and lost the drawing; put the
        # logo paragraph back at the top of the body, above the hotel name line.
        xml = xml.replace("<w:body>", "<w:body>" + _paragraph(w, h), 1)
        rel_info, rels = parts["word/_rels/document.xml.rels"]
        rel_xml = rels.decode("utf-8")
        if REL_ID not in rel_xml:
            rel_xml = rel_xml.replace(
                "</Relationships>",
                f'<Relationship Id="{REL_ID}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image1.png"/></Relationships>',
            )
            parts["word/_rels/document.xml.rels"] = (rel_info, rel_xml.encode("utf-8"))
    xml = xml.replace('<wp:extent cx="1485900" cy="830580"/>', f'<wp:extent cx="{cx}" cy="{cy}"/>')
    xml = xml.replace('<a:ext cx="1485900" cy="830580"/>', f'<a:ext cx="{cx}" cy="{cy}"/>')
    xml = xml.replace('<a:effectLst><a:softEdge rad="112500"/></a:effectLst>', "")
    xml = xml.replace('<wp:docPr id="934625279" name="Picture 1"/>', f'<wp:docPr id="934625279" {MARK}/>')
    parts["word/document.xml"] = (info, xml.encode("utf-8"))
    return parts


def _paragraph(w: int, h: int) -> str:
    cy = HEIGHT_EMU
    cx = round(cy * w / h)
    return (
        '<w:p><w:pPr><w:spacing w:before="0" w:after="0"/><w:jc w:val="center"/></w:pPr><w:r><w:drawing>'
        '<wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" distT="0" distB="0" distL="0" distR="0">'
        f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="9001" {MARK}/>'
        '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        '<pic:nvPicPr><pic:cNvPr id="0" name="hotel-logo-transparent.png"/><pic:cNvPicPr/></pic:nvPicPr>'
        f'<pic:blipFill><a:blip xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:embed="{REL_ID}"/>'
        '<a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
        '</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>'
    )


def has_logo(docx: bytes) -> bool:
    """True when the .docx carries the transparent logo picture (used by the tests)."""
    with zipfile.ZipFile(BytesIO(docx)) as z:
        document = z.read("word/document.xml").decode("utf-8")
        if MARK not in document or "<w:drawing>" not in document:
            return False
        media = [n for n in z.namelist() if n.startswith("word/media/") and z.read(n) == LOGO.read_bytes()]
        return bool(media)


def main() -> int:
    for name, edit in (("clearance.docx", _clearance),):
        path = FORMS / name
        if has_logo(path.read_bytes()):
            print(name, "already has the logo")
            continue
        _rewrite(path, edit)
        print(name, "logo added")
    return 0


if __name__ == "__main__":
    sys.exit(main())
