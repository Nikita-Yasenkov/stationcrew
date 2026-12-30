"""Changes the words of one paragraph in a Word file. Only the runs with changed words are written again; everything else stays as Word wrote it."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from difflib import SequenceMatcher
from itertools import groupby
from typing import Any
from xml.parsers import expat
from xml.sax.saxutils import escape

from . import office
from .office import OfficeError, end_of, tag_end

WORD = {"http://schemas.openxmlformats.org/wordprocessingml/2006/main", "http://purl.oclc.org/ooxml/wordprocessingml/main"}
THING = "\ufffc"  # Stands for what isn't text: a picture, a note, a page break.
SIGNS = {"tab": "\t", "cr": "\n", "noBreakHyphen": "\u2011", "softHyphen": "\u00ad"}
UNSEEN = {"lastRenderedPageBreak", "commentReference", "annotationRef", "delText", "delInstrText"}  # They stay where they are, and need no sign.
OWN_LOCK = {"dataBinding", "checkbox", "dropDownList", "comboBox", "date", "picture", "showingPlcHdr", "docPartList"}  # Word fills these in, or offers a choice.
MOST = 100_000  # characters in a new paragraph
COMPARED = 4_000_000  # pairs of words. Beyond that, everything between the first and the last change counts as one change.
SPACE = "http://www.w3.org/XML/1998/namespace space"
WORD_ONLY = "This part can only be changed in Word."


@dataclass(eq=False)
class Region:
    """A link, a field or a content control: something with a beginning and an end that words can be inside of."""

    start: int
    end: int = 0
    locked: bool = False
    code: str = ""
    result: bool = True  # False while a field's code is read, which nobody sees


@dataclass(eq=False)
class Child:
    """One part of a run, such as a piece of text or a tab."""

    start: int
    end: int
    kind: str
    pieces: list[tuple[str, str]] = field(default_factory=list)  # ("keep", "del" or "new", character)
    touched: bool = False


@dataclass(eq=False)
class Run:
    start: int
    end: int = 0
    look: bytes = b""
    added: bool = False  # inside a tracked insertion
    hidden: bool = False
    children: list[Child] = field(default_factory=list)


@dataclass(eq=False)
class Unit:
    """One character, or one thing that isn't text."""

    text: str
    fixed: bool
    regions: list[Region]
    run: Run | None
    child: Child | None
    at: int = 0  # its number in the child
    span: tuple[int, int] = (0, 0)


@dataclass
class Paragraph:
    raw: bytes
    start: int = 0
    end: int = 0
    look: bytes = b""  # what new words look like in an empty paragraph
    units: list[Unit] = field(default_factory=list)
    runs: list[Run] = field(default_factory=list)
    base: list[Region] = field(default_factory=list)  # what the paragraph begins in
    tail: list[Region] = field(default_factory=list)  # and what it ends in

    @property
    def text(self) -> str:
        return "".join(unit.text for unit in self.units)


class _Found(Exception):
    pass


def _on(value: str | None) -> bool:
    return value not in {"0", "false", "off"}


def read_paragraph(raw: bytes, number: int) -> Paragraph:
    """The paragraph with this number, counted from 0 through the whole document, those in text boxes too."""
    office.check_encoding(raw)
    parser = office.xml_parser(" ")
    out = Paragraph(raw)
    path: list[str] = []
    regions: list[Region] = []  # the open ones
    fields: list[Region] = []
    ending: list[Region] = []  # fields that end in this run
    count = -1
    props = skip = added = 0
    mine = in_run = False
    run: Run | None = None
    child: Child | None = None
    look_at = 0
    words: list[str] | None = None
    starts: list[int] = []  # of the open elements
    spaces: list[bool] = []  # whether spaces at the edges of a text count, for every open element
    run_start = [0]

    def value(attrs: dict[str, str]) -> str | None:
        return next((text for name, text in attrs.items() if name.rpartition(" ")[2] == "val"), None)

    def give(text: str, kind: str, at: int, fixed: bool) -> None:
        """Something the reader of the document sees."""
        if not mine or any(not item.result for item in fields) or (run and run.hidden):
            return
        fixed = fixed or any(item.locked for item in regions)
        out.units.append(Unit(text, fixed, list(regions), run, child, len(child.pieces) if child else 0, (at, 0)))
        if child:
            child.pieces.append(("keep", text))

    def start(name: str, attrs: dict[str, str]) -> None:
        nonlocal count, props, skip, added, mine, in_run, run, child, look_at, words
        uri, _, kind = name.rpartition(" ")
        word, at, above = uri in WORD, parser.CurrentByteIndex, path[-1] if path else ""
        path.append(kind if word else f":{kind}")
        starts.append(at)
        spaces.append(attrs[SPACE] == "preserve" if SPACE in attrs else bool(spaces and spaces[-1]))
        if word and kind == "p":
            count += 1
            if count == number:
                if skip or "txbxContent" in path:
                    raise OfficeError(WORD_ONLY)
                mine, out.start, out.base = True, at, list(regions)
        if props:
            if kind == "vanish" and path[-3:-1] == ["r", "rPr"] and run and _on(value(attrs)):
                run.hidden = True
            elif above == "sdtPr" and (kind in OWN_LOCK or (kind == "lock" and value(attrs) in {"contentLocked", "sdtContentLocked"})):
                regions[-1].locked = True
            elif kind == "rPr" and above == "pPr" and mine:
                look_at = at
            return
        if skip:
            return
        if word and kind.endswith("Pr"):
            props = len(path)
            look_at = at if kind == "rPr" else 0
            return
        if in_run:
            if mine and run:
                child = Child(at, at, kind)
                run.children.append(child)
            if word and kind == "t":
                words = []
                return
            if word and kind == "instrText":
                words = []
                return
            if word and kind == "fldChar":
                state = next((text for key, text in attrs.items() if key.endswith("fldCharType")), "")
                if state == "begin":
                    fields.append(Region(run_start[0], result=False))
                    regions.append(fields[-1])
                elif state == "separate" and fields:
                    fields[-1].result = True
                    fields[-1].locked = fields[-1].code.split()[:1] != ["HYPERLINK"]
                elif state == "end" and fields:
                    done = fields.pop()
                    done.result = True
                    ending.append(done)
                    if done in regions:
                        regions.remove(done)
            elif word and kind in SIGNS:
                give(SIGNS[kind], kind, at, False)
            elif word and kind == "br" and next((text for key, text in attrs.items() if key.endswith("type")), "textWrapping") == "textWrapping":
                give("\n", kind, at, False)
            elif not (word and kind in UNSEEN):
                give(THING, kind, at, True)
            skip = len(path)
        elif word and kind == "r":
            in_run, run_start[0] = True, at
            if mine:
                run = Run(at, added=added > 0)
                out.runs.append(run)
        elif word and kind in {"del", "moveFrom"}:
            skip = len(path)
        elif word and kind in {"ins", "moveTo"}:
            added += 1
        elif word and kind in {"hyperlink", "sdt"}:
            regions.append(Region(at))
        elif word and kind == "fldSimple":
            code = next((text for key, text in attrs.items() if key.endswith("instr")), "")
            regions.append(Region(at, locked=code.split()[:1] != ["HYPERLINK"]))
        elif not word:
            give(THING, kind, at, True)  # a formula, for example
            skip = len(path)

    def text(data: str) -> None:
        if words is not None:
            words.append(data)

    def end(name: str) -> None:
        nonlocal props, skip, added, mine, in_run, run, child, words
        kind, depth = path[-1], len(path)
        at = end_of(raw, starts.pop(), parser.CurrentByteIndex)
        above = path[-2] if depth > 1 else ""
        path.pop()
        kept = spaces.pop()
        if props:
            if kind == "rPr" and look_at and (depth == props or above == "pPr"):
                if above == "r" and run:
                    run.look = raw[look_at:at]
                elif above == "pPr" and mine:
                    out.look = raw[look_at:at]
            if depth == props:
                props = 0
            return
        if skip:
            if depth == skip:
                skip = 0
                if child:
                    child.end = at
                    child = None
                if out.units and not out.units[-1].span[1]:
                    out.units[-1].span = (out.units[-1].span[0], at)
            return
        if kind == "t" and words is not None:
            if child:
                child.end = at
                shown = re.sub(r"[\t\r\n]", " ", "".join(words))
                for letter in shown if kept else shown.strip(" "):
                    give(letter, kind, child.start, False)
            words = child = None
        elif kind == "instrText" and words is not None:
            if fields:
                fields[-1].code += "".join(words)
            if child:
                child.end = at
            words = child = None
        elif kind == "r":
            in_run = False
            if run:
                run.end = at
                run = None
            for item in ending:
                item.end = at
            ending.clear()
        elif kind in {"ins", "moveTo"}:
            added -= 1
        elif kind in {"hyperlink", "sdt", "fldSimple"}:
            # A field can begin inside and end after it, so it isn't always the last one.
            last = next(i for i in range(len(regions) - 1, -1, -1) if regions[i] not in fields)
            regions.pop(last).end = at
        elif kind == "p" and mine:
            out.end, out.tail = at, list(regions)
            raise _Found

    parser.StartElementHandler, parser.EndElementHandler, parser.CharacterDataHandler = start, end, text
    try:
        parser.Parse(raw, True)
    except _Found:
        return out
    except (expat.ExpatError, IndexError) as exc:
        raise OfficeError("This file is damaged.") from exc
    raise OfficeError("This paragraph is no longer in the file.")


def differences(old: str, new: str, whole: bool) -> list[tuple[int, int, str, str]]:
    """What to replace in old: from, to, the new text, and whether that continues the word "before" or "after" it. Word by word, so that the words between keep their look. whole keeps changed words in one piece."""
    a, b = (re.findall(r"\w+|\W", text) for text in (old, new))
    top = 0
    while top < min(len(a), len(b)) and a[top] == b[top]:
        top += 1
    last = 0
    while last < min(len(a), len(b)) - top and a[-1 - last] == b[-1 - last]:
        last += 1
    x, y = a[top : len(a) - last], b[top : len(b) - last]
    at = sum(map(len, a[:top]))
    steps = SequenceMatcher(None, x, y, autojunk=False).get_opcodes() if len(x) * len(y) <= COMPARED else [("replace", 0, len(x), 0, len(y))]
    out = []
    for kind, i1, i2, j1, j2 in steps:
        was, now = "".join(x[i1:i2]), "".join(y[j1:j2])
        if kind != "equal":
            begin, end = 0, 0
            if not whole:
                while begin < min(len(was), len(now)) and was[begin] == now[begin]:
                    begin += 1
                while end < min(len(was), len(now)) - begin and was[-1 - end] == now[-1 - end]:
                    end += 1
            out.append((at + begin, at + len(was) - end, now[begin : len(now) - end], "before" if begin else "after" if end else ""))
        at += len(was)
    return out


def _parts(text: str, p: str, tag: str) -> bytes:
    """Text as Word writes it, with its own signs for tabs and new lines."""
    made = []
    for part in re.split(r"([\t\n])", text):
        if part in {"\t", "\n"}:
            made.append(f"<{p}{'tab' if part == chr(9) else 'br'}/>")
        elif part:
            made.append(f'<{p}{tag} xml:space="preserve">{escape(part)}</{p}{tag}>')
    return "".join(made).encode()


class _Marks:
    """Tracked changes, written the way Word does."""

    def __init__(self, raw: bytes) -> None:
        self.next = max((int(item) for item in re.findall(rb"\bid=\"(\d{1,9})\"", raw)), default=0) + 1
        self.when = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    def wrap(self, kind: str, p: str, inner: bytes) -> bytes:
        self.next += 1
        return f'<{p}{kind} {p}id="{self.next}" {p}author="stationcrew" {p}date="{self.when}">'.encode() + inner + f"</{p}{kind}>".encode()


def _rebuilt(raw: bytes, run: Run, p: str, marks: _Marks | None) -> bytes:
    """The run with its changed parts. With tracked changes it becomes several, because each is all kept, removed or added."""
    groups: list[tuple[str, bytes]] = []

    def add(state: str, inner: bytes) -> None:
        if groups and groups[-1][0] == state:
            groups[-1] = (state, groups[-1][1] + inner)
        else:
            groups.append((state, inner))

    for child in run.children:
        if not child.touched:
            add("keep", raw[child.start : child.end])
            continue
        pieces = [(state, text, child.kind != "t" and state != "new") for state, text in child.pieces if marks or state != "del"]  # the last says: a sign such as a tab, as it is
        for (state, sign), same in groupby(((("keep" if state == "new" and (not marks or run.added) else state), text, sign) for state, text, sign in pieces), key=lambda item: (item[0], item[2])):
            add(state, raw[child.start : child.end] if sign else _parts("".join(text for _, text, _ in same), p, "delText" if state == "del" else "t"))
    head, close = raw[run.start : tag_end(raw, run.start)] + run.look, f"</{p}r>".encode()
    if not groups:
        return head + close
    return b"".join(head + inner + close if state == "keep" else marks.wrap("del" if state == "del" else "ins", p, head + inner + close) for state, inner in groups)  # type: ignore[union-attr]


def _changed(paragraph: Paragraph, new: str, tracked: bool) -> bytes:
    raw, units = paragraph.raw, paragraph.units
    p = raw[paragraph.start + 1 : tag_end(raw, paragraph.start)].split()[0].rstrip(b"/>").decode()[:-1]  # "w:", or nothing
    if tracked and not p:
        raise OfficeError("This file is written in an unusual way. Change it in Word.")
    marks = _Marks(raw) if tracked else None
    splices: list[office.Splice] = []
    extra: list[tuple[Child, int, str]] = []
    for start, end, text, joins in differences(paragraph.text, new, tracked):
        if any(unit.fixed for unit in units[start:end]):
            raise OfficeError(f"{THING} stands for something that isn't text, such as a picture or a note. It has to stay." if any(unit.text == THING for unit in units[start:end]) else "This change touches words that Word fills in by itself, such as a page number or a date. Change them in Word.")
        if THING in text:
            raise OfficeError(f"{THING} can't be added or moved here. Do that in Word.")
        for unit in units[start:end]:
            unit.child.pieces[unit.at] = ("del", unit.text)  # type: ignore[union-attr]
            unit.child.touched = True  # type: ignore[union-attr]
        if not text:
            continue
        if start < end:
            # The new words look like the first ones they replace.
            unit = next(units[i] for i in range(end - 1, start - 1, -1) if units[i].child is units[start].child)
            extra.append((unit.child, unit.at + 1, text))  # type: ignore[arg-type]
            unit.child.touched = True  # type: ignore[union-attr]
            continue
        before, after = units[start - 1] if start else None, units[start] if start < len(units) else None
        left, right = before.regions if before else paragraph.base, after.regions if after else paragraph.tail
        around = [item for item in left if item in right]
        if any(item.locked for item in around):
            raise OfficeError("Word fills in these words by itself, such as a page number or a date. Change them in Word.")
        beside = {"before": before, "after": after}.get(joins)  # part of a word goes with its word, a link too
        if not beside or beside.fixed:
            beside = next((unit for unit in (before, after) if unit and not unit.fixed and unit.regions == around), None)
        if beside:
            extra.append((beside.child, beside.at + (beside is before), text))  # type: ignore[arg-type]
            beside.child.touched = True  # type: ignore[union-attr]
            continue
        # Nothing here can take the words in, so they get a run of their own.
        near = before or after
        run = near.run if near else None
        if near:
            outer = next((item for item in near.regions if item not in around), None)
            ends = (outer.start, outer.end) if outer else (run.start, run.end) if run else near.span
            at = ends[1] if near is before else ends[0]
            if not at:
                raise OfficeError(WORD_ONLY)
        elif raw[paragraph.start : paragraph.end].endswith(b"/>") and tag_end(raw, paragraph.start) == paragraph.end:
            at = -1
        else:
            at = raw.rindex(b"</", paragraph.start, paragraph.end)
        look = run.look if run else paragraph.runs[-1].look if paragraph.runs else re.sub(rb"<(?:[\w.-]+:)?(ins|del|moveFrom|moveTo)\b[^>]*/>|<([\w.-]+:)?rPrChange\b.*?</(?:[\w.-]+:)?rPrChange>", b"", paragraph.look, flags=re.DOTALL)
        made = f"<{p}r>".encode() + look + _parts(text, p, "t") + f"</{p}r>".encode()
        if marks and not (run and run.added):
            made = marks.wrap("ins", p, made)
        splices.append((at, at, made) if at >= 0 else (paragraph.start, paragraph.end, raw[paragraph.start : paragraph.end - 2].rstrip() + b">" + made + f"</{p}p>".encode()))
    # From the end, so that the numbers of the characters before stay right.
    for child, at, text in sorted(extra, key=lambda item: -item[1]):
        child.pieces[at:at] = [("new", letter) for letter in text]
    splices += [(run.start, run.end, _rebuilt(raw, run, p, marks)) for run in paragraph.runs if any(child.touched for child in run.children)]
    return office.splice(raw, splices)


def _open(data: bytes) -> tuple[office.Pack, bool]:
    """The file, and whether changes to it are tracked."""
    pack = office.Pack(data, "word/document.xml")
    settings = pack.target(pack.main, "settings")
    if settings.lower() not in pack.names:
        return pack, False
    raw = pack.read(settings)
    get = lambda attrs, name: next((value for key, value in attrs.items() if office.local(key) == name), None)
    tracked = any(_on(get(attrs, "val")) for attrs in pack.elements(raw, "trackRevisions"))
    for attrs in pack.elements(raw, "documentProtection"):
        if get(attrs, "enforcement") in {"1", "true", "on"}:
            if get(attrs, "edit") != "trackedChanges":
                raise OfficeError("This document is protected. Change it in Word.")
            tracked = True
    return pack, tracked


def read(data: bytes, number: int) -> dict[str, Any]:
    pack, tracked = _open(data)
    paragraph = read_paragraph(pack.text, number)
    return {"text": paragraph.text, "tracked": tracked, "things": any(unit.text == THING for unit in paragraph.units)}


def change(data: bytes, number: int, text: str, was: str) -> bytes:
    """The file with other words in this paragraph. was is what the user started from: after a change by someone else, the number can mean another paragraph."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if len(text) > MOST:
        raise OfficeError("This text is too long for a paragraph.")
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", text):
        raise OfficeError("This text has a character that Word can't store.")
    pack, tracked = _open(data)
    paragraph = read_paragraph(pack.text, number)
    if paragraph.text != was:
        raise OfficeError("This paragraph was moved or changed by someone else in the meantime. Copy your text, then open the paragraph again.")
    if paragraph.text == text:
        return data
    return pack.saved({pack.names[pack.main.lower()]: _changed(paragraph, text, tracked)}, set())
