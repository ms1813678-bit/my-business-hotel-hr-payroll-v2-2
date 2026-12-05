"""Tiny PDF text probe for tests: decodes the text each embedded TrueType subset draws, through the PDF's own ToUnicode
tables, so a test can see which font drew which characters. Handles the ASCII85 + Flate streams reportlab writes."""
import base64
import re
import zlib


def _objects(pdf):
    return {int(m.group(1)): m.group(2) for m in re.finditer(rb"(\d+) 0 obj\s*(.*?)endobj", pdf, re.S)}


def _stream(obj):
    m = re.search(rb"stream\r?\n", obj)
    if not m:
        return None
    # Take exactly /Length bytes: compressed data may itself end in a byte that looks like whitespace, and
    # stripping it truncates the stream (the Chinese payslip content stream does end that way).
    length = re.search(rb"/Length (\d+)", obj)
    start = m.end()
    data = obj[start:start + int(length.group(1))] if length else obj[start:].split(b"endstream")[0]
    if b"/ASCII85Decode" in obj:
        data = base64.a85decode(data[:-2] if data.endswith(b"~>") else data)
    if b"/FlateDecode" in obj:
        data = zlib.decompress(data)
    return data


def _unescape(raw):
    out = bytearray()
    i = 0
    while i < len(raw):
        c = raw[i]
        if c == 0x5C and i + 1 < len(raw):
            n = raw[i + 1]
            if 0x30 <= n <= 0x37:
                j = i + 1
                while j < len(raw) and j < i + 4 and 0x30 <= raw[j] <= 0x37:
                    j += 1
                out.append(int(raw[i + 1:j], 8) & 0xFF)
                i = j
                continue
            out.append({0x6E: 10, 0x72: 13, 0x74: 9, 0x62: 8, 0x66: 12}.get(n, n))
            i += 2
            continue
        out.append(c)
        i += 1
    return bytes(out)


def text_by_font(pdf: bytes) -> dict:
    """{BaseFont name: text drawn with that font}, for embedded TrueType subsets."""
    objs = _objects(pdf)
    fonts, tounicode, resource = {}, {}, {}
    for num, obj in objs.items():
        m = re.search(rb"/BaseFont\s*/(\S+)", obj)
        if m and b"/ToUnicode" in obj:
            fonts[num] = m.group(1).decode()
            cmap = _stream(objs[int(re.search(rb"/ToUnicode (\d+) 0 R", obj).group(1))]).decode("latin1")
            tounicode[num] = {int(a, 16): chr(int(b, 16)) for a, b in re.findall(r"<([0-9A-Fa-f]{2})> <([0-9A-Fa-f]{4})>", cmap)}
    for obj in objs.values():
        for m in re.finditer(rb"/(F\d+\+?\d*)\s+(\d+) 0 R", obj):
            if int(m.group(2)) in fonts:
                resource[m.group(1)] = int(m.group(2))
    drawn = {}
    for obj in objs.values():
        try:
            content = _stream(obj)
        except Exception:
            continue
        if not content or b" Tf" not in content:
            continue
        current = None
        for tok in re.finditer(rb"/(F\d+\+?\d*) [\d.]+ Tf|\(((?:\\.|[^\\)])*)\) Tj", content):
            if tok.group(1):
                current = resource.get(tok.group(1))
            elif current is not None:
                table = tounicode[current]
                drawn.setdefault(fonts[current], []).append("".join(table.get(b, "?") for b in _unescape(tok.group(2))))
    return {name: "".join(parts) for name, parts in drawn.items()}
