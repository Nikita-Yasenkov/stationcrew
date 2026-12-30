"""Small Word files for the tests, written by hand so that no library is needed."""

from __future__ import annotations

import base64
import io
import zipfile
from xml.sax.saxutils import escape

DOT = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")
_NAMES = " ".join(f'xmlns:{key}="{value}"' for key, value in {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main", "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships", "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006", "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing", "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture", "c": "http://schemas.openxmlformats.org/drawingml/2006/chart", "wps": "http://schemas.microsoft.com/office/word/2010/wordprocessingShape", "v": "urn:schemas-microsoft-com:vml",
}.items())
_BY = 'w:id="{}" w:author="Ann" w:date="2026-12-01T10:00:00Z"'
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml"


def run(text: str, look: str = "", tag: str = "t") -> str:
    return f'<w:r>{f"<w:rPr>{look}</w:rPr>" if look else ""}<w:{tag} xml:space="preserve">{escape(text)}</w:{tag}></w:r>'


def p(*inner: str, look: str = "") -> str:
    """A paragraph. Plain words become a run."""
    return f'<w:p>{f"<w:pPr>{look}</w:pPr>" if look else ""}{"".join(part if part.startswith("<w:") or part.startswith("<m:") else run(part) for part in inner)}</w:p>'


def added(text: str) -> str:
    return f'<w:ins {_BY.format(1)}>{run(text)}</w:ins>'


def removed(text: str) -> str:
    return f'<w:del {_BY.format(2)}>{run(text, tag="delText")}</w:del>'


def moved(away: str, here: str) -> str:
    return f'<w:moveFrom {_BY.format(3)}>{run(away)}</w:moveFrom><w:moveTo {_BY.format(4)}>{run(here)}</w:moveTo>'


def table(rows: list[list[str]]) -> str:
    edge = "".join(f'<w:{side} w:val="single" w:sz="4" w:color="808080"/>' for side in ("top", "left", "bottom", "right", "insideH", "insideV"))
    return f'<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/><w:tblBorders>{edge}</w:tblBorders></w:tblPr>' + "".join("<w:tr>" + "".join(f"<w:tc><w:tcPr/>{p(text)}</w:tc>" for text in row) + "</w:tr>" for row in rows) + "</w:tbl>"


def picture(width: int = 100, height: int = 40) -> str:
    size = f'cx="{width * 9525}" cy="{height * 9525}"'
    return f'<w:r><w:drawing><wp:inline><wp:extent {size}/><wp:docPr id="1" name="Dot"/><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic><pic:blipFill><a:blip r:embed="dot"/></pic:blipFill><pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext {size}/></a:xfrm></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>'


def chart() -> str:
    return '<w:r><w:drawing><wp:inline><wp:extent cx="952500" cy="952500"/><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart"><c:chart r:id="none"/></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>'


def text_box(text: str, old: bool = True) -> str:
    """As Word writes it: for new programs, and once more for old ones."""
    inner = f"<w:txbxContent>{p(text)}</w:txbxContent>"
    again = f'<mc:Fallback><w:pict><v:shape style="width:150pt;height:40pt" fillcolor="#ffffcc"><v:textbox>{inner}</v:textbox></v:shape></w:pict></mc:Fallback>' if old else ""
    return f'<w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing><wp:inline><wp:extent cx="1905000" cy="508000"/><a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"><wps:wsp><wps:spPr/><wps:txbx>{inner}</wps:txbx></wps:wsp></a:graphicData></a:graphic></wp:inline></w:drawing></mc:Choice>{again}</mc:AlternateContent></w:r>'


def link(text: str, name: str) -> str:
    return f'<w:hyperlink r:id="{name}">{run(text)}</w:hyperlink>'


def make(*body: str, header: str = "", footer: str = "", comment: str = "", note: str = "", links: dict[str, str] | None = None, page: str = "") -> bytes:
    """body is what p(), table() and the others return. page is a web page inside the file, shown with <w:altChunk r:id="page"/>."""
    parts = {"header1": ("hdr", "header", p(header)), "footer1": ("ftr", "footer", p(footer))}
    if comment:
        parts["comments"] = ("comments", "comments", f'<w:comment w:id="0" w:author="Bea" w:date="2026-12-01T10:00:00Z">{p(comment)}</w:comment>')
    if note:
        parts["footnotes"] = ("footnotes", "footnotes", f'<w:footnote w:id="1">{p(note)}</w:footnote>')
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as pack:
        pack.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/><Default Extension="html" ContentType="text/html"/>'
                      f'<Override PartName="/word/document.xml" ContentType="{_TYPE}.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="{_TYPE}.styles+xml"/>' + "".join(f'<Override PartName="/word/{name}.xml" ContentType="{_TYPE}.{kind}+xml"/>' for name, (_, kind, _) in parts.items()) + "</Types>")
        rels = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        pack.writestr("_rels/.rels", f'{rels}<Relationship Id="rId1" Type="{_REL}/officeDocument" Target="word/document.xml"/></Relationships>')
        own = [("styles", "styles", "styles.xml"), ("dot", "image", "media/dot.png"), *((name, kind, f"{name}.xml") for name, (_, kind, _) in parts.items()), *([("page", "aFChunk", "page.html")] if page else [])]
        pack.writestr("word/_rels/document.xml.rels", rels + "".join(f'<Relationship Id="{name}" Type="{_REL}/{kind}" Target="{target}"/>' for name, kind, target in own)
                      + "".join(f'<Relationship Id="{name}" Type="{_REL}/hyperlink" Target="{escape(target)}" TargetMode="External"/>' for name, target in (links or {}).items()) + "</Relationships>")
        end = '<w:sectPr><w:headerReference w:type="default" r:id="header1"/><w:footerReference w:type="default" r:id="footer1"/><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="708" w:footer="708"/></w:sectPr>'
        pack.writestr("word/document.xml", f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:document {_NAMES}><w:body>{"".join(body)}{end}</w:body></w:document>')
        pack.writestr("word/styles.xml", f'<w:styles {_NAMES}><w:docDefaults><w:rPrDefault><w:rPr><w:sz w:val="24"/></w:rPr></w:rPrDefault></w:docDefaults><w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:rPr><w:b/><w:sz w:val="40"/></w:rPr></w:style></w:styles>')
        for name, (root, _, inner) in parts.items():
            pack.writestr(f"word/{name}.xml", f"<w:{root} {_NAMES}>{inner}</w:{root}>")
        pack.writestr("word/media/dot.png", DOT)
        if page:
            pack.writestr("word/page.html", page)
    return out.getvalue()


BREAK = '<w:p><w:r><w:br w:type="page"/></w:r></w:p>'
COMMENTED = '<w:commentRangeStart w:id="0"/>' + run("commented") + '<w:commentRangeEnd w:id="0"/><w:r><w:commentReference w:id="0"/></w:r>'
NOTED = '<w:r><w:footnoteReference w:id="1"/></w:r>'
