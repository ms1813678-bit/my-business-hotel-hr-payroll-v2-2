"""Generic Word (.docx) template fill engine for the extracted forms (item 9).

A template is an ordinary .docx file that carries ``{{snake_case}}``
placeholders in its text. This module fills those placeholders with plain
string values and returns the filled document as bytes. It uses only the
standard library: a .docx is a zip of XML parts, and filling is text
replacement inside ``w:t`` runs, so the hotel laptop needs no extra package.

Placeholders may be split across several runs by the word processor; the
engine matches against the concatenated run text of each part and puts the
replacement into the run where the placeholder starts, keeping that run's
formatting and leaving all other runs untouched. Modified text nodes get
``xml:space="preserve"`` so Word keeps any leading or trailing spaces in the
inserted value.

Only the parts a form can show are filled: ``word/document.xml`` and any
``word/header*.xml`` / ``word/footer*.xml``. Values are XML-escaped. Both
directions are strict: a placeholder without a value, or a value without a
matching placeholder, raises :class:`TemplateFillError` so a typo can never
silently produce a form with a raw ``{{...}}`` left in it.
"""
from __future__ import annotations

import re
import zipfile
from io import BytesIO
from xml.sax.saxutils import escape, unescape

__all__ = ["TemplateFillError", "fill_template", "list_placeholders"]

_FILLABLE_PART = re.compile(r"^word/(?:document|header\d*|footer\d*)\.xml$")
_TEXT_NODE = re.compile(r"<w:t((?:\s[^>]*)?)>(.*?)</w:t>", re.DOTALL)
_PLACEHOLDER = re.compile(r"\{\{([a-z][a-z0-9_]*)\}\}")
_XML_ENTITIES = {"quot": '"', "apos": "'", "lt": "<", "gt": ">", "amp": "&"}
_SPACE_PRESERVE = ' xml:space="preserve"'


class TemplateFillError(Exception):
    """The template and the values do not match, or the file is not a .docx."""


def _decode(text: str) -> str:
    return unescape(text, _XML_ENTITIES)


def _text_nodes(part_xml: str) -> list[re.Match[str]]:
    return list(_TEXT_NODE.finditer(part_xml))


def _logical_text(nodes: list[re.Match[str]]) -> tuple[str, list[int]]:
    """Concatenated unescaped node texts plus each node's start offset."""
    starts: list[int] = []
    chunks: list[str] = []
    offset = 0
    for node in nodes:
        starts.append(offset)
        decoded = _decode(node.group(2))
        chunks.append(decoded)
        offset += len(decoded)
    return "".join(chunks), starts


def _placeholder_names(part_xml: str) -> set[str]:
    nodes = _text_nodes(part_xml)
    logical, _ = _logical_text(nodes)
    return {match.group(1) for match in _PLACEHOLDER.finditer(logical)}


def list_placeholders(template_bytes: bytes) -> set[str]:
    """Return every placeholder name the template asks for, across all parts."""
    names: set[str] = set()
    try:
        archive = zipfile.ZipFile(BytesIO(template_bytes))
    except zipfile.BadZipFile as exc:
        raise TemplateFillError("الملف ليس مستند Word صالحًا (docx).") from exc
    with archive:
        for info in archive.infolist():
            if _FILLABLE_PART.match(info.filename):
                part_xml = _decode_part(archive.read(info.filename))
                names |= _placeholder_names(part_xml)
    return names


def _decode_part(data: bytes) -> str:
    """The XML of one archive part, refused in words when it is not UTF-8.

    `decode("utf-8")` on a part written in another encoding raised UnicodeDecodeError, which is not a TemplateFillError,
    so an archive that is not UTF-8 answered 500 instead of saying the file cannot be read (review D14, 16 Dec 2026).
    """
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TemplateFillError("الملف ليس مستند Word صالحًا (docx).") from exc


def _fill_part(part_xml: str, values: dict[str, str]) -> str:
    nodes = _text_nodes(part_xml)
    if not nodes:
        return part_xml
    logical, starts = _logical_text(nodes)
    matches = list(_PLACEHOLDER.finditer(logical))
    if not matches:
        return part_xml

    texts = [_decode(node.group(2)) for node in nodes]
    # Per-node edits in original local coordinates: (start, end, replacement).
    # Placeholder matches never overlap, so a node's edits never overlap, and
    # applying each node's edits right-to-left against its original text keeps
    # every offset valid no matter how lengths change.
    edits: dict[int, list[tuple[int, int, str]]] = {}

    def node_at(position: int) -> tuple[int, int]:
        for index in range(len(nodes) - 1, -1, -1):
            if starts[index] <= position:
                return index, position - starts[index]
        return 0, position

    def add_edit(index: int, start: int, end: int, replacement: str) -> None:
        edits.setdefault(index, []).append((start, end, replacement))

    for match in matches:
        value = values[match.group(1)]
        first, first_offset = node_at(match.start())
        last, last_offset = node_at(match.end() - 1)
        last_offset += 1
        if first == last:
            add_edit(first, first_offset, last_offset, value)
        else:
            add_edit(first, first_offset, len(texts[first]), value)
            for middle in range(first + 1, last):
                add_edit(middle, 0, len(texts[middle]), "")
            add_edit(last, 0, last_offset, "")

    touched: set[int] = set()
    for index, node_edits in edits.items():
        text = texts[index]
        for start, end, replacement in sorted(node_edits, reverse=True):
            text = text[:start] + replacement + text[end:]
        texts[index] = text
        touched.add(index)

    rebuilt: list[str] = []
    cursor = 0
    for index, node in enumerate(nodes):
        rebuilt.append(part_xml[cursor:node.start()])
        if index in touched:
            attributes = node.group(1) or ""
            if "xml:space" not in attributes:
                attributes = _SPACE_PRESERVE + attributes
            rebuilt.append(f"<w:t{attributes}>{escape(texts[index])}</w:t>")
        else:
            rebuilt.append(node.group(0))
        cursor = node.end()
    rebuilt.append(part_xml[cursor:])
    return "".join(rebuilt)


def fill_template(template_bytes: bytes, values: dict[str, str]) -> bytes:
    """Fill every placeholder in ``template_bytes`` and return the new .docx.

    Raises :class:`TemplateFillError` when the file is not a .docx, when the
    template asks for a placeholder that has no value, or when a value has no
    matching placeholder in the template.
    """
    try:
        source = zipfile.ZipFile(BytesIO(template_bytes))
    except zipfile.BadZipFile as exc:
        raise TemplateFillError("الملف ليس مستند Word صالحًا (docx).") from exc

    asked = list_placeholders(template_bytes)
    given = set(values)
    missing = asked - given
    if missing:
        raise TemplateFillError(
            "النموذج يطلب حقولًا بلا قيم: " + "، ".join(sorted(missing))
        )
    extra = given - asked
    if extra:
        raise TemplateFillError(
            "قيم بلا خانة مطابقة في النموذج: " + "، ".join(sorted(extra))
        )

    output = BytesIO()
    with source, zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            data = source.read(info.filename)
            if _FILLABLE_PART.match(info.filename):
                part_xml = _decode_part(data)
                data = _fill_part(part_xml, values).encode("utf-8")
            target.writestr(info, data)
    return output.getvalue()
