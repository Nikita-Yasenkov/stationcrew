"""Changes one cell of an Excel file. Only the text of that cell is replaced, so everything else stays as Excel wrote it."""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any
from xml.parsers import expat
from xml.sax.saxutils import escape, quoteattr

from . import formulas

Splice = tuple[int, int, bytes]  # from, to, and what comes there
CHECKS = 3_000_000  # After so many comparisons, every formula counts as one that needs the changed cell.
LONGEST = 32_767  # characters in a cell


class CellError(Exception):
    """Raised for a change that can't be made here without harm to the file."""


@dataclass
class Formula:
    row: int
    col: int
    text: str
    tag: tuple[int, int]  # where the cell's start tag is
    formula: tuple[int, int] = (0, 0)
    value: tuple[int, int] = (0, 0)
    kind: str = ""
    shared: str = ""
    area: str = ""


@dataclass
class Sheet:
    raw: bytes
    data: tuple[int, int, int] = (0, 0, 0)  # <sheetData>: where it starts, where its start tag ends, where it ends
    prefix: str = ""
    rows: dict[int, tuple[int, int, int]] = field(default_factory=dict)  # the same three, but only of rows near the wanted cell
    cells: list[tuple[int, int, int]] = field(default_factory=list)  # column, start and end of every cell in the wanted row
    formulas: list[Formula] = field(default_factory=list)
    merged: list[str] = field(default_factory=list)
    protected: bool = False
    unnamed: bool = False  # rows or cells that don't say which they are
    after: tuple[int, int] | None = None  # the first row below the wanted one: its number and where it starts


def _local(name: str) -> str:
    return name.rpartition(":")[2]


def _parser() -> Any:
    parser = expat.ParserCreate()
    parser.buffer_text = True

    def refuse(*_: Any) -> None:
        raise CellError("This file has parts that Excel files don't have.")

    parser.StartDoctypeDeclHandler = refuse
    return parser


def _tag_end(raw: bytes, start: int) -> int:
    """Where a start tag ends. A > can be part of an attribute."""
    quote = 0
    for at in range(start, len(raw)):
        byte = raw[at]
        if quote:
            quote = 0 if byte == quote else quote
        elif byte in b"\"'":
            quote = byte
        elif byte == 62:
            return at + 1
    raise CellError("This file is damaged.")


def _end(raw: bytes, at: int) -> int:
    """After an element, from where the parser says it ends: at its closing tag, or already after a tag that closes itself."""
    return raw.index(b">", at) + 1 if raw.startswith(b"</", at) else at


def read_sheet(raw: bytes, row: int = 0) -> Sheet:
    """Everything needed to change a cell in this row, and all formulas."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")) or re.match(rb"<\?xml[^>]*encoding=[\"'](?!utf-?8)", raw, re.I):
        raise CellError("This file is written in an unusual way. Change it in Excel.")
    sheet = Sheet(raw)
    parser = _parser()
    r = c = 0
    row_start = row_tag = cell_start = part_start = 0
    formula: Formula | None = None
    words: list[str] | None = None

    def start(name: str, attrs: dict[str, str]) -> None:
        nonlocal r, c, row_start, row_tag, cell_start, part_start, formula, words
        at, kind = parser.CurrentByteIndex, _local(name)
        if kind == "c":
            if "r" in attrs:
                found, c = formulas.place(attrs["r"])
                if found != r:
                    raise CellError("This file is damaged.")
            else:
                c += 1
                sheet.unnamed = True
            cell_start, formula = at, None
        elif kind == "f":
            part_start, words = at, []
            formula = Formula(r, c, "", (cell_start, _tag_end(raw, cell_start)), kind=attrs.get("t", ""), shared=attrs.get("si", ""), area=attrs.get("ref", ""))
        elif kind in {"v", "is"} and formula:
            part_start = at
        elif kind == "row":
            if "r" in attrs:
                r = int(attrs["r"])
            else:
                r += 1
                sheet.unnamed = True
            c, row_start, row_tag = 0, at, _tag_end(raw, at)
            if r > row and sheet.after is None:
                sheet.after = (r, at)
        elif kind == "sheetData":
            sheet.data, sheet.prefix = (at, _tag_end(raw, at), 0), name[: -len(kind)]
        elif kind == "mergeCell":
            sheet.merged.append(attrs.get("ref", ""))
        elif kind == "sheetProtection":
            sheet.protected = attrs.get("sheet") in {"1", "true"}

    def text(data: str) -> None:
        if words is not None:
            words.append(data)

    def end(name: str) -> None:
        nonlocal formula, words
        kind = _local(name)
        if kind not in {"c", "f", "v", "is", "row", "sheetData"}:
            return
        at = _end(raw, parser.CurrentByteIndex)
        if kind == "f" and formula and words is not None:
            formula.text, formula.formula, words = "".join(words), (part_start, at), None
        elif kind in {"v", "is"} and formula:
            formula.value = (part_start, at)
        elif kind == "c":
            if r == row:
                sheet.cells.append((c, cell_start, at))
            if formula:
                sheet.formulas.append(formula)
            formula = None
        elif kind == "row" and r == row:
            sheet.rows[r] = (row_start, row_tag, at)
        elif kind == "sheetData":
            sheet.data = (*sheet.data[:2], at)

    parser.StartElementHandler, parser.EndElementHandler, parser.CharacterDataHandler = start, end, text
    try:
        parser.Parse(raw, True)
    except (expat.ExpatError, formulas.FormulaError, ValueError) as exc:
        raise CellError("This file is damaged.") from exc
    if not sheet.data[2]:
        raise CellError("This sheet can't be changed here.")
    _spread(sheet)
    return sheet


def _spread(sheet: Sheet) -> None:
    """Cells that share a formula have it written only in the first one. Work it out for the others."""
    first = {item.shared: item for item in sheet.formulas if item.kind == "shared" and item.text}
    for item in sheet.formulas:
        if item.kind == "shared" and not item.text and (origin := first.get(item.shared)):
            try:
                item.text = formulas.shifted(origin.text, item.row - origin.row, item.col - origin.col)
            except formulas.FormulaError:
                item.text = ""


def splice(raw: bytes, changes: list[Splice]) -> bytes:
    out, at = [], 0
    for start, end, new in sorted(changes):
        if start < at:
            raise CellError("This cell can't be changed here.")
        out += [raw[at:start], new]
        at = end
    return b"".join([*out, raw[at:]])


def _inside(area: str, row: int, col: int) -> bool:
    first, _, last = area.replace("$", "").partition(":")
    try:
        (r1, c1), (r2, c2) = formulas.place(first), formulas.place(last or first)
    except formulas.FormulaError:
        return False
    return r1 <= row <= r2 and c1 <= col <= c2


def _new_cell(prefix: str, name: str, style: str, kind: str, value: Any) -> bytes:
    p, look = prefix, f" s={quoteattr(style)}" if style else ""
    start = f"<{p}c r=\"{name}\"{look}"
    if kind == "empty":
        return f"{start}/>".encode() if style else b""
    if kind == "text":
        return f'{start} t="inlineStr"><{p}is><{p}t xml:space="preserve">{escape(value)}</{p}t></{p}is></{p}c>'.encode()
    if kind == "formula":
        return f"{start}><{p}f>{escape(value)}</{p}f></{p}c>".encode()
    if kind == "bool":
        return f'{start} t="b"><{p}v>{int(value)}</{p}v></{p}c>'.encode()
    return f"{start}><{p}v>{value!r}</{p}v></{p}c>".encode()


def _clean(kind: str, value: Any, sheets: list[str]) -> Any:
    if kind == "text":
        value = str(value).replace("\r\n", "\n")
        if len(value) > LONGEST:
            raise CellError("This text is too long for a cell.")
        if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", value):
            raise CellError("This text has a character that Excel can't store.")
        return re.sub(r"_(?=x[0-9A-Fa-f]{4}_)", "_x005F_", value)  # Excel reads _x000D_ as a line end
    if kind == "formula":
        value = str(value).strip().removeprefix("=").strip()
        try:
            formulas.check(value, sheets)
        except formulas.FormulaError as exc:
            raise CellError(str(exc)) from exc
        return value
    if kind == "number":
        try:
            value = float(value)
        except ValueError as exc:
            raise CellError("That is not a number.") from exc
        if value != value or value in (float("inf"), float("-inf")):
            raise CellError("That is not a number.")
        return int(value) if value.is_integer() and abs(value) < 1e15 else value
    return bool(value) if kind == "bool" else ""


class Book:
    """The parts of a workbook, and which of them are its sheets."""

    def __init__(self, data: bytes) -> None:
        try:
            self.pack = zipfile.ZipFile(io.BytesIO(data))
            self.names = {info.filename.lower(): info.filename for info in self.pack.infolist()}
            self.main = self._target("", "officeDocument") or "xl/workbook.xml"
            self.workbook = self.read(self.main)
        except (zipfile.BadZipFile, KeyError, NotImplementedError, RuntimeError, OSError) as exc:
            raise CellError("This file is damaged.") from exc
        if any(name.startswith("_xmlsignatures/") for name in self.names):
            raise CellError("This file is signed. A change here would break the signature.")
        links = {link["Id"]: link for link in self.links(self.main)}
        self.sheets = {attrs["name"]: links[key]["Target"] for attrs in self._elements(self.workbook, "sheet") if (key := next((value for name, value in attrs.items() if _local(name) == "id"), "")) in links}

    def read(self, name: str) -> bytes:
        return self.pack.read(self.names[name.lower()])

    @staticmethod
    def _elements(raw: bytes, wanted: str) -> list[dict[str, str]]:
        found: list[dict[str, str]] = []
        parser = _parser()
        parser.StartElementHandler = lambda name, attrs: found.append(attrs) if _local(name) == wanted else None
        try:
            parser.Parse(raw, True)
        except expat.ExpatError as exc:
            raise CellError("This file is damaged.") from exc
        return found

    @staticmethod
    def rels(part: str) -> str:
        folder, name = posixpath.split(part)
        return posixpath.join(folder, "_rels", f"{name}.rels")

    def links(self, part: str) -> list[dict[str, str]]:
        """What a part points to, with whole paths."""
        name = self.rels(part)
        if name.lower() not in self.names:
            return []
        return [{**link, "Target": posixpath.normpath(posixpath.join("/", posixpath.dirname(part), link.get("Target", ""))).lstrip("/")} for link in self._elements(self.read(name), "Relationship") if link.get("TargetMode") != "External"]

    def _target(self, part: str, kind: str) -> str:
        return next((link["Target"] for link in self.links(part) if link.get("Type", "").endswith(f"/{kind}")), "")

    def saved(self, parts: dict[str, bytes], gone: set[str]) -> bytes:
        """The same file with these parts changed."""
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as pack:
            pack.comment = self.pack.comment
            for info in self.pack.infolist():
                if info.filename in gone:
                    continue
                made = zipfile.ZipInfo(info.filename, info.date_time)
                made.compress_type, made.external_attr, made.create_system, made.comment = info.compress_type, info.external_attr, info.create_system, info.comment
                if made.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}:
                    made.compress_type = zipfile.ZIP_DEFLATED
                pack.writestr(made, parts[info.filename] if info.filename in parts else self.pack.read(info))
        return out.getvalue()


def _filled(item: Formula) -> list[tuple[int, int]]:
    """The cells that get their value from this formula."""
    if item.kind != "array":
        return [(item.row, item.col)]
    try:
        first, _, last = item.area.replace("$", "").partition(":")
        (r1, c1), (r2, c2) = formulas.place(first), formulas.place(last or first)
    except formulas.FormulaError:
        return [(item.row, item.col)]
    return [(r, c) for r in range(r1, min(r2, r1 + 1000) + 1) for c in range(c1, min(c2, c1 + 100) + 1)]


def _dependents(book: Book, sheets: dict[str, Sheet], where: tuple[str, int, int]) -> dict[str, list[Formula]]:
    """Every formula whose result can change with this cell, also through other formulas."""
    names = {name.lower(): name for name in book.sheets}
    single: dict[tuple[str, int, int], list[tuple[str, Formula]]] = defaultdict(list)
    wide: dict[str, list[tuple[int, int, int, int, str, Formula]]] = defaultdict(list)
    waiting = deque([where])
    done: set[int] = set()
    found: dict[str, list[Formula]] = defaultdict(list)

    def add(name: str, item: Formula) -> None:
        if id(item) not in done:
            done.add(id(item))
            found[name].append(item)
            for row, col in _filled(item):
                waiting.append((name, row, col))

    for name, sheet in sheets.items():
        for item in sheet.formulas:
            areas = formulas.needs(item.text) if item.text else None
            if areas is None or item.kind == "dataTable":
                add(name, item)
                continue
            for on, r1, c1, r2, c2 in areas:
                target = names.get(on.lower(), "") if on else name
                if (r2 - r1 + 1) * (c2 - c1 + 1) <= 16:
                    for r in range(r1, r2 + 1):
                        for c in range(c1, c2 + 1):
                            single[target, r, c].append((name, item))
                else:
                    wide[target].append((r1, c1, r2, c2, name, item))
    checks = 0
    while waiting:
        on, row, col = waiting.popleft()
        for name, item in single.pop((on, row, col), ()):
            add(name, item)
        left = []
        for area in wide[on]:
            r1, c1, r2, c2, name, item = area
            if r1 <= row <= r2 and c1 <= col <= c2:
                add(name, item)
            elif id(item) not in done:
                left.append(area)
        checks += len(wide[on])
        wide[on] = left
        if checks > CHECKS:
            for name, sheet in sheets.items():
                for item in sheet.formulas:
                    add(name, item)
            break
    return found


def _without_result(raw: bytes, item: Formula) -> list[Splice]:
    if item.value == (0, 0):
        return []
    start, end = item.tag
    tag = re.sub(rb"\st\s*=\s*(\"[^\"]*\"|'[^']*')", b"", raw[start:end])
    return [(*item.value, b""), (start, end, tag)]


def _guard(book: Book, part: str, sheet: Sheet, row: int, col: int) -> None:
    """Refuse what Excel wouldn't allow either, or would call damage."""
    if sheet.protected:
        raise CellError("This sheet is protected. Change it in Excel.")
    for item in sheet.formulas:
        if item.kind in {"array", "dataTable"} and _inside(item.area, row, col):
            raise CellError("This cell belongs to a formula that fills several cells. Change it in Excel.")
    for area in sheet.merged:
        if _inside(area, row, col) and formulas.place(area.partition(":")[0]) != (row, col):
            raise CellError("This cell is hidden under a merged one.")
    for link in book.links(part):
        kind = link.get("Type", "").rpartition("/")[2]
        if kind == "table":
            head = book._elements(book.read(link["Target"]), "table")[0]
            (r1, c1), (r2, c2) = (formulas.place(name) for name in (head["ref"].split(":") * 2)[:2])
            if c1 <= col <= c2 and ((head.get("headerRowCount") != "0" and row == r1) or (head.get("totalsRowCount", "0") != "0" and row == r2)):
                raise CellError("This is the name of a column, or a total, in a table. Change it in Excel.")
        elif kind == "pivotTable":
            if any(_inside(place.get("ref", ""), row, col) for place in book._elements(book.read(link["Target"]), "location")):
                raise CellError("This cell belongs to a pivot table. Change it in Excel.")


def _place_cell(sheet: Sheet, row: int, col: int, kind: str, value: Any) -> list[Splice]:
    name, raw, p = f"{formulas.letters(col)}{row}", sheet.raw, sheet.prefix
    for c, start, end in sheet.cells:
        if c == col:
            style = re.search(rb"\ss\s*=\s*[\"'](\d+)[\"']", raw[start:_tag_end(raw, start)])
            return [(start, end, _new_cell(p, name, style[1].decode() if style else "", kind, value))]
    made = _new_cell(p, name, "", kind, value)
    if not made:
        return []
    if sheet.unnamed:
        raise CellError("This file doesn't say where its cells are. Change it in Excel.")
    if row in sheet.rows:
        start, tag, end = sheet.rows[row]
        head = re.sub(rb"\sspans\s*=\s*(\"[^\"]*\"|'[^']*')", b"", raw[start:tag])
        if raw[:tag].endswith(b"/>"):
            return [(start, end, head[:-2].rstrip() + b">" + made + f"</{p}row>".encode())]
        at = next((begin for c, begin, _ in sheet.cells if c > col), raw.rindex(b"</", start, end))
        return [(start, tag, head), (at, at, made)] if at > tag else [(start, tag, head + made)]
    line = f'<{p}row r="{row}">'.encode() + made + f"</{p}row>".encode()
    if sheet.after:
        return [(sheet.after[1], sheet.after[1], line)]
    start, tag, end = sheet.data
    if raw[:tag].endswith(b"/>"):
        return [(start, end, raw[start:tag][:-2].rstrip() + b">" + line + f"</{p}sheetData>".encode())]
    at = raw.rindex(b"</", start, end)
    return [(at, at, line)]


def _calculate_on_opening(raw: bytes) -> bytes:
    """Tell Excel that results are missing."""
    found = re.search(rb"<(?:\w+:)?calcPr\b", raw)
    if found:
        end = _tag_end(raw, found.start())
        tag = re.sub(rb"\sfullCalcOnLoad\s*=\s*(\"[^\"]*\"|'[^']*')", b"", raw[found.start():end])
        close = b"/>" if tag.endswith(b"/>") else b">"
        return raw[:found.start()] + tag[: -len(close)].rstrip() + b' fullCalcOnLoad="1"' + close + raw[end:]
    # It has its place in the order of the parts.
    for name in (rb"definedNames", rb"externalReferences", rb"functionGroups", rb"sheets"):
        for ending in (rb"</((?:\w+:)?)" + name + rb"\s*>", rb"<((?:\w+:)?)" + name + rb"\s*/>"):
            if found := re.search(ending, raw):
                return raw[: found.end()] + b"<" + found[1] + b'calcPr fullCalcOnLoad="1"/>' + raw[found.end():]
    raise CellError("This file is damaged.")


def _without_link(raw: bytes, element: bytes, key: bytes, wanted: re.Pattern[bytes]) -> bytes:
    out = raw
    for found in reversed(list(re.finditer(rb"<(?:\w+:)?" + element + rb"\b[^>]*?/>", raw))):
        value = re.search(rb"\s" + key + rb"\s*=\s*[\"']([^\"']*)[\"']", found[0])
        if value and wanted.search(value[1]):
            out = out[: found.start()] + out[found.end():]
    return out


def change(data: bytes, sheet_name: str, cell: str, kind: str, value: Any = "") -> bytes:
    """The file with one cell changed. kind is number, text, bool, formula (in English, without results) or empty."""
    book = Book(data)
    if sheet_name not in book.sheets:
        raise CellError("This sheet is no longer in the file.")
    try:
        row, col = formulas.place(cell)
    except formulas.FormulaError as exc:
        raise CellError(str(exc)) from exc
    value = _clean(kind, value, list(book.sheets))
    part = book.sheets[sheet_name]
    try:
        sheets = {}
        for name, path in book.sheets.items():
            raw = book.read(path)
            if name == sheet_name or re.search(rb"<(?:\w+:)?f[\s>/]", raw):
                sheets[name] = read_sheet(raw, row if name == sheet_name else 0)
        sheet = sheets[sheet_name]
        _guard(book, part, sheet, row, col)
    except (KeyError, IndexError, formulas.FormulaError) as exc:
        raise CellError("This file is damaged.") from exc
    old = next((item for item in sheet.formulas if (item.row, item.col) == (row, col)), None)
    edits: dict[str, list[Splice]] = {sheet_name: _place_cell(sheet, row, col, kind, value)}
    if old:
        sheet.formulas.remove(old)
        if old.kind == "shared" and old.area:
            # The others only point to this formula, so each gets it written out.
            for item in sheet.formulas:
                if item.kind == "shared" and item.shared == old.shared:
                    if not item.text:
                        raise CellError("Other cells use this cell's formula. Change it in Excel.")
                    edits[sheet_name].append((*item.formula, f"<{sheet.prefix}f>{escape(item.text)}</{sheet.prefix}f>".encode()))
    if kind == "formula":
        sheet.formulas.append(Formula(row, col, value, (0, 0)))
        others = _dependents(book, {name: Sheet(b"", formulas=[item for item in one.formulas if (name, item.row, item.col) != (sheet_name, row, col)]) for name, one in sheets.items()}, (sheet_name, row, col))
        own = {(name, item.row, item.col) for name, items in others.items() for item in items if item.text and formulas.needs(item.text) is not None} | {(sheet_name, row, col)}
        names = {name.lower(): name for name in book.sheets}
        for on, r1, c1, r2, c2 in formulas.needs(value) or []:
            target = names.get(on.lower(), "") if on else sheet_name
            if any(name == target and r1 <= r <= r2 and c1 <= c <= c2 for name, r, c in own):
                raise CellError("This formula would need its own result.")
    later = _dependents(book, sheets, (sheet_name, row, col))
    for name, items in later.items():
        for item in items:
            if (name, item.row, item.col) != (sheet_name, row, col):
                edits.setdefault(name, []).extend(_without_result(sheets[name].raw, item))
    real = {name.lower(): name for name in book.names.values()}
    parts = {real[book.sheets[name].lower()]: splice(sheets[name].raw, changes) for name, changes in edits.items() if changes}
    gone: set[str] = set()
    if kind == "formula" or any(later.values()):
        parts[real[book.main.lower()]] = _calculate_on_opening(book.workbook)
    if old or kind == "formula":
        # The order in which Excel calculates. It makes a new one, but a wrong one counts as damage.
        chains = [link["Target"] for link in book.links(book.main) if link.get("Type", "").endswith("/calcChain")]
        gone = {real[name.lower()] for name in chains if name.lower() in real}
        if gone:
            rels = real[book.rels(book.main).lower()]
            parts[rels] = _without_link(book.read(rels), b"Relationship", b"Type", re.compile(rb"/calcChain$"))
            types = real["[content_types].xml"]
            parts[types] = _without_link(book.read(types), b"Override", b"PartName", re.compile(rb"/calcChain\.xml$", re.I))
    return book.saved(parts, gone)
