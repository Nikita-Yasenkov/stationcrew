"""Small PDFs for the tests, written by hand so that no library is needed."""

from __future__ import annotations

import hashlib
import zlib

_PAD = bytes.fromhex("28BF4E5E4E758A4164004E56FFFA01082E2E00B6D0683E802F0CA9FE6453697A")
_ID = b"0123456789abcdef"


def _rc4(key: bytes, data: bytes) -> bytes:
    box, j, out = list(range(256)), 0, bytearray()
    for i in range(256):
        j = (j + box[i] + key[i % len(key)]) % 256
        box[i], box[j] = box[j], box[i]
    i = j = 0
    for byte in data:
        i = (i + 1) % 256
        j = (j + box[i]) % 256
        box[i], box[j] = box[j], box[i]
        out.append(byte ^ box[(box[i] + box[j]) % 256])
    return bytes(out)


def _build(objects: list[bytes], trailer: bytes = b"") -> bytes:
    out, places = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n"), []
    for number, body in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % place for place in places)
    return bytes(out + b"trailer\n<< /Size %d /Root 1 0 R %s >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, trailer, start))


def _stream(data: bytes, head: bytes = b"") -> bytes:
    return b"<< /Length %d %s >>\nstream\n%s\nendstream" % (len(data), head, data)


def make(pages: list[str], *, password: str = "", asian: bool = False, scan: bool = False, links: tuple[str, ...] = (), script: str = "", size: tuple[int, int] = (595, 842), filler: int = 0, form: bool = False, signed: bool = False, sums: bool = False) -> bytes:
    """A page for each text. asian writes it with a font that isn't in the file, scan makes it a picture. form puts a text field, a box to tick and a list on the first page."""
    key, trailer = b"", b""
    if password:
        padded = (password.encode() + _PAD)[:32]
        owner = _rc4(hashlib.md5(padded).digest()[:5], padded)
        key = hashlib.md5(padded + owner + (-4).to_bytes(4, "little", signed=True) + _ID).digest()[:5]
    objects: list[bytes] = [b"", b""]

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    def stream(data: bytes, head: bytes = b"") -> int:
        number = len(objects) + 1
        if key:
            data = _rc4(hashlib.md5(key + number.to_bytes(3, "little") + b"\0\0").digest()[:10], data)
        return add(_stream(data, head))

    if asian:
        inner = add(b"<< /Type /Font /Subtype /CIDFontType0 /BaseFont /HeiseiKakuGo-W5 /CIDSystemInfo << /Registry (Adobe) /Ordering (Japan1) /Supplement 2 >> /DW 1000 >>")
        font = add(b"<< /Type /Font /Subtype /Type0 /BaseFont /HeiseiKakuGo-W5 /Encoding /UniJIS-UTF16-H /DescendantFonts [%d 0 R] >>" % inner)
    else:
        font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    bodies = []
    fields: list[int] = []
    for index, text in enumerate(pages):
        more = b""
        if scan:
            pixels = bytes((x // 8 + y // 8 + index) % 2 * 200 + 20 for y in range(200) for x in range(200))
            image = stream(zlib.compress(pixels), b"/Type /XObject /Subtype /Image /Width 200 /Height 200 /ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode")
            content, more = b"q %d 0 0 %d 0 0 cm /I Do Q" % size, b"/XObject << /I %d 0 R >>" % image
        else:
            shown = b"<%s>" % text.encode("utf-16-be").hex().encode() if asian else b"(%s)" % text.encode("latin-1")
            content = b"BT /F 24 Tf 60 %d Td %s Tj ET" % (size[1] - 80, shown)
        if filler:
            stream(bytes(filler))
        body = stream(content)
        notes = []
        if not index:
            for row, link in enumerate(links):
                notes.append(add(b"<< /Type /Annot /Subtype /Link /Rect [60 %d 300 %d] /Border [0 0 1] /A << /S /URI /URI (%s) >> >>" % (600 - row * 40, 630 - row * 40, link.encode())))
            if form or signed:
                look = b"/BBox [0 0 20 20] /Type /XObject /Subtype /Form"
                yes, no = stream(b"4 4 12 12 re f", look), stream(b"", look)
                action = b"/AA << /K << /S /JavaScript /JS (x = 1) >> >>" if sums else b""
                fields += [
                    add(b"<< /Type /Annot /Subtype /Widget /FT /Tx /T (name) /TU (Your name) /V (Ann) /DA (/F 12 Tf 0 g) /F 4 /Rect [60 660 300 684] %s >>" % action),
                    add(b"<< /Type /Annot /Subtype /Widget /FT /Btn /T (agree) /TU (I agree) /V /Off /AS /Off /F 4 /Rect [60 620 80 640] /AP << /N << /Yes %d 0 R /Off %d 0 R >> >> >>" % (yes, no)),
                    add(b"<< /Type /Annot /Subtype /Widget /FT /Ch /Ff 131072 /T (color) /TU (Color) /V (red) /Opt [(red) (blue)] /DA (/F 12 Tf 0 g) /F 4 /Rect [60 580 200 604] >>"),
                ]
                notes += fields
                if signed:
                    fields.append(add(b"<< /FT /Sig /T (sign) /V << /Type /Sig /Filter /Adobe.PPKLite /ByteRange [0 10 20 10] /Contents <00> >> >>"))
        bodies.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Resources << /Font << /F %d 0 R >> %s >> /Contents %d 0 R /Annots [%s] >>" % (*size, font, more, body, b" ".join(b"%d 0 R" % note for note in notes)))
    kids = [add(body) for body in bodies]  # together, as in most real files, so finding a page doesn't mean reading all
    acro = b"/AcroForm << /Fields [%s] /DA (/F 12 Tf 0 g) /DR << /Font << /F %d 0 R >> >> >>" % (b" ".join(b"%d 0 R" % one for one in fields), font) if fields else b""
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R %s %s >>" % (acro, b"/OpenAction << /S /JavaScript /JS (%s) >>" % script.encode() if script else b"")
    objects[1] = b"<< /Type /Pages /Count %d /Kids [%s] >>" % (len(kids), b" ".join(b"%d 0 R" % kid for kid in kids))
    if key:
        lock = add(b"<< /Filter /Standard /V 1 /R 2 /Length 40 /P -4 /O <%s> /U <%s> >>" % (owner.hex().encode(), _rc4(key, _PAD).hex().encode()))
        trailer = b"/Encrypt %d 0 R /ID [<%s> <%s>]" % (lock, _ID.hex().encode(), _ID.hex().encode())
    return _build(objects, trailer)
