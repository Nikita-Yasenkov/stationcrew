"""Excel and Word files are ZIP folders with XML inside. This changes single places in them and leaves the rest as it is."""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
from typing import Any
from xml.parsers import expat

Splice = tuple[int, int, bytes]  # from, to, and what comes there


class OfficeError(Exception):
    """Raised for a change that can't be made here without harm to the file."""


def local(name: str) -> str:
    return name.rpartition(":")[2]


def xml_parser(between: str | None = None) -> Any:
    """With between, names come with their namespace before this character."""
    parser = expat.ParserCreate(namespace_separator=between)
    parser.buffer_text = True

    def refuse(*_: Any) -> None:
        raise OfficeError("This file has parts that Office files don't have.")

    parser.StartDoctypeDeclHandler = refuse
    return parser


def check_encoding(raw: bytes) -> None:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")) or re.match(rb"<\?xml[^>]*encoding=[\"'](?!utf-?8)", raw, re.IGNORECASE):
        raise OfficeError("This file is written in an unusual way. Change it in its own program.")


def tag_end(raw: bytes, start: int) -> int:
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
    raise OfficeError("This file is damaged.")


def end_of(raw: bytes, start: int, at: int) -> int:
    """After an element, from where it starts and where the parser says it ends: at its closing tag, or already after a tag that closes itself."""
    return at if raw[at - 2 : at] == b"/>" and tag_end(raw, start) == at else raw.index(b">", at) + 1


def splice(raw: bytes, changes: list[Splice]) -> bytes:
    out, at = [], 0
    for start, end, new in sorted(changes):
        if start < at:
            raise OfficeError("This place can't be changed here.")
        out += [raw[at:start], new]
        at = end
    return b"".join([*out, raw[at:]])


class Pack:
    """The parts of an Excel or Word file."""

    def __init__(self, data: bytes, main: str) -> None:
        try:
            self.pack = zipfile.ZipFile(io.BytesIO(data))
            self.names = {info.filename.lower(): info.filename for info in self.pack.infolist()}
            self.main = self.target("", "officeDocument") or main
            self.text = self.read(self.main)
        except (zipfile.BadZipFile, KeyError, NotImplementedError, RuntimeError, OSError) as exc:
            raise OfficeError("This file is damaged.") from exc
        if any(name.startswith("_xmlsignatures/") for name in self.names):
            raise OfficeError("This file is signed. A change here would break the signature.")

    def read(self, name: str) -> bytes:
        return self.pack.read(self.names[name.lower()])

    @staticmethod
    def elements(raw: bytes, wanted: str) -> list[dict[str, str]]:
        found: list[dict[str, str]] = []
        parser = xml_parser()
        parser.StartElementHandler = lambda name, attrs: found.append(attrs) if local(name) == wanted else None
        try:
            parser.Parse(raw, True)
        except expat.ExpatError as exc:
            raise OfficeError("This file is damaged.") from exc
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
        return [{**link, "Target": posixpath.normpath(posixpath.join("/", posixpath.dirname(part), link.get("Target", ""))).lstrip("/")} for link in self.elements(self.read(name), "Relationship") if link.get("TargetMode") != "External"]

    def target(self, part: str, kind: str) -> str:
        return next((link["Target"] for link in self.links(part) if link.get("Type", "").endswith(f"/{kind}")), "")

    def saved(self, parts: dict[str, bytes], gone: set[str]) -> bytes:
        """The same file with these parts changed."""
        for raw in parts.values():
            self.elements(raw, "")  # Better no change than a file its own program can't open.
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
