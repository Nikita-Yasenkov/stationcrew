"""Changing the words of a paragraph in a Word file, without a browser and without Word."""

from __future__ import annotations

import io
import re
import unittest
import zipfile
from collections.abc import Callable

from stationcrew import paragraphs
from stationcrew.office import OfficeError
from tests import words as w

BOLD = "<w:b/>"


def field(code: str, shown: str) -> str:
    return f'<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> {code} </w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r>{w.run(shown)}<w:r><w:fldChar w:fldCharType="end"/></w:r>'


def control(inner: str, look: str = "") -> str:
    return f"<w:sdt><w:sdtPr>{look}</w:sdtPr><w:sdtContent>{inner}</w:sdtContent></w:sdt>"


def body(data: bytes) -> str:
    text = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()
    return text[text.index("<w:body>") + 8 : text.index("<w:sectPr>")]


def with_settings(data: bytes, inner: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as old, zipfile.ZipFile(out, "w") as new:
        for info in old.infolist():
            raw = old.read(info)
            if info.filename == "word/_rels/document.xml.rels":
                raw = raw.replace(b"</Relationships>", b'<Relationship Id="set" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/></Relationships>')
            new.writestr(info, raw)
        new.writestr("word/settings.xml", f'<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">{inner}</w:settings>')
    return out.getvalue()


class ParagraphTests(unittest.TestCase):
    def change(self, paragraph: str, old: str, new: str, tracked: bool = False) -> str:
        """The paragraph after its text went from old to new. The ones around it must not change."""
        data = w.make(w.p("Before"), paragraph, w.p("After"))
        if tracked:
            data = with_settings(data, "<w:trackRevisions/>")
        self.assertEqual(paragraphs.read(data, 1)["text"], old)
        made = paragraphs.change(data, 1, new, old)
        self.assertEqual(paragraphs.read(made, 1)["text"], new)
        got = body(made)
        self.assertTrue(got.startswith(w.p("Before")) and got.endswith(w.p("After")), got)
        return got[len(w.p("Before")) : len(got) - len(w.p("After"))]

    def refuse(self, paragraph: str, edit: Callable[[str], str], why: str, **kinds: str) -> None:
        data = w.make(paragraph, **kinds)
        old = paragraphs.read(data, 0)["text"]
        with self.assertRaisesRegex(OfficeError, why):
            paragraphs.change(data, 0, edit(old), old)

    def test_words_keep_the_look_of_their_neighbours(self) -> None:
        line = w.p(w.run("The "), w.run("quick", BOLD), w.run(" brown fox & co"), look='<w:jc w:val="center"/>')
        self.assertEqual(self.change(line, "The quick brown fox & co", "The slow brown <cat> & co"), w.p(w.run("The "), w.run("slow", BOLD), w.run(" brown <cat> & co"), look='<w:jc w:val="center"/>'))
        # Both ends change, and the bold word between them stays bold.
        self.assertEqual(self.change(line, "The quick brown fox & co", "A quick brown fox"), w.p(w.run("A "), w.run("quick", BOLD), w.run(" brown fox"), look='<w:jc w:val="center"/>'))
        # New words belong to what is before them.
        self.assertEqual(self.change(line, "The quick brown fox & co", "The quickest brown fox & co"), w.p(w.run("The "), w.run("quickest", BOLD), w.run(" brown fox & co"), look='<w:jc w:val="center"/>'))

    def test_empty_and_emptied(self) -> None:
        self.assertEqual(self.change("<w:p/>", "", "New"), "<w:p><w:r>" + w.run("New")[5:] + "</w:p>")
        look = '<w:rPr><w:ins w:id="7" w:author="Ann"/><w:b/></w:rPr>'
        self.assertEqual(self.change(w.p(look=look), "", "New"), w.p(w.run("New", BOLD), look=look))
        # What was bold is bold again when new words come.
        gone = self.change(w.p(w.run("Old", BOLD)), "Old", "")
        self.assertEqual(self.change(gone, "", "New"), gone.replace("</w:p>", w.run("New", BOLD) + "</w:p>"))

    def test_lines_and_tabs(self) -> None:
        line = w.p("<w:r><w:t>One</w:t><w:tab/><w:t>two</w:t><w:br/><w:t>three</w:t><w:noBreakHyphen/></w:r>")
        self.assertEqual(self.change(line, "One\ttwo\nthree\u2011", "One\tand two\nthree\u2011"), line.replace("<w:t>two</w:t>", '<w:t xml:space="preserve">and </w:t><w:t>two</w:t>'))
        self.assertEqual(self.change(line, "One\ttwo\nthree\u2011", "Onetwothree\u2011"), line.replace("<w:tab/><w:t>two</w:t><w:br/>", '<w:t xml:space="preserve">two</w:t>'))
        self.assertEqual(self.change(w.p("ab"), "ab", "a\n\tb"), w.p('<w:r><w:t xml:space="preserve">a</w:t><w:br/><w:tab/><w:t xml:space="preserve">b</w:t></w:r>'))
        # Spaces that Word leaves out don't appear by a change.
        self.assertEqual(self.change(w.p("<w:r><w:t>\n  a b </w:t></w:r>"), "a b", "a c"), w.p("a c"))

    def test_what_is_not_text_stays(self) -> None:
        line = w.p(w.run("See "), w.picture(), w.run(" and"), w.NOTED, w.COMMENTED)
        old = "See \ufffc and\ufffccommented"
        got = self.change(line, old, "Look \ufffc and\ufffcnoted")
        self.assertEqual(got, line.replace("See ", "Look ").replace("commented", "noted"))
        # Between two things there is no text to join, so the words get a run of their own.
        two = w.p(w.picture(), w.NOTED)
        self.assertEqual(self.change(two, "\ufffc\ufffc", "\ufffc and \ufffc"), w.p(w.picture(), w.run(" and "), w.NOTED))
        formula = "<m:oMath><m:r><m:t>x</m:t></m:r></m:oMath>"
        self.assertEqual(self.change(w.p(formula), "\ufffc", "\ufffc is x"), w.p(formula, w.run(" is x")))
        self.refuse(line, lambda text: text.replace("\ufffc", "", 1), "has to stay")
        self.refuse(line, lambda text: text + "\ufffc", "can't be added")
        self.refuse(w.p(w.text_box("In the box")), lambda text: "x" + text[:0], "has to stay")
        with self.assertRaisesRegex(OfficeError, "only be changed in Word"):
            paragraphs.read(w.make(w.p(w.text_box("In the box"))), 1)

    def test_links_and_fields(self) -> None:
        line = w.p(w.run("Go "), w.link("here", "x"), w.run("."))
        self.assertEqual(self.change(line, "Go here.", "Go there."), w.p(w.run("Go "), w.link("there", "x"), w.run(".")))
        self.assertEqual(self.change(line, "Go here.", "Go here now."), w.p(w.run("Go "), w.link("here", "x"), w.run(" now.")))
        end = w.p(w.link("here", "x"))
        self.assertEqual(self.change(end, "here", "here now"), w.p(w.link("here", "x"), w.run(" now")))
        self.assertEqual(self.change(end, "here", "Go here"), w.p(w.run("Go "), w.link("here", "x")))
        page = w.p(w.run("Page "), field("PAGE", "12"))
        self.assertEqual(self.change(page, "Page 12", "On page 12"), page.replace("Page ", "On page "))
        self.assertEqual(self.change(page, "Page 12", "Page 12 of many"), page.replace("</w:p>", w.run(" of many") + "</w:p>"))
        self.refuse(page, lambda text: "Page 13", "by itself")
        self.refuse(page, lambda text: "Page 1 2", "by itself")
        self.assertIn("there", self.change(w.p(field('HYPERLINK "https://example.com"', "here")), "here", "there"))
        self.refuse(w.p('<w:fldSimple w:instr=" DATE ">' + w.run("today") + "</w:fldSimple>"), lambda text: "tomorrow", "by itself")

    def test_content_controls(self) -> None:
        self.assertEqual(self.change(w.p(control(w.run("Ann"))), "Ann", "Bea"), w.p(control(w.run("Bea"))))
        for look in ('<w:lock w:val="contentLocked"/>', "<w:dataBinding/>", "<w:date/>", "<w:showingPlcHdr/>"):
            self.refuse(w.p(control(w.run("Ann"), look)), lambda text: "Bea", "by itself")
        # One around several paragraphs counts too.
        self.refuse(control(w.p("Ann"), "<w:dataBinding/>"), lambda text: "Bea", "by itself")

    def test_tracked_changes(self) -> None:
        # Removed words aren't part of the text, and stay removed.
        line = w.p(w.run("Pay "), w.removed("ten"), w.added("twenty"), w.run(" euros"))
        self.assertEqual(self.change(line, "Pay twenty euros", "Pay thirty euros"), w.p(w.run("Pay "), w.removed("ten"), w.added("thirty"), w.run(" euros")))
        # In a document that records changes, this one is recorded too.
        got = self.change(w.p(w.run("Pay ten euros", BOLD)), "Pay ten euros", "Pay twelve euros", tracked=True)
        got = re.sub(r'w:id="\d+" w:author="stationcrew" w:date="[^"]+"', "BY", got)
        self.assertEqual(got, w.p(w.run("Pay ", BOLD), f'<w:del BY>{w.run("ten", BOLD, "delText")}</w:del>', f'<w:ins BY>{w.run("twelve", BOLD)}</w:ins>', w.run(" euros", BOLD)))
        got = self.change(line, "Pay twenty euros", "Pay thirty euros", tracked=True)
        self.assertRegex(got, r'<w:ins w:id="1"[^>]*><w:del w:id="\d+" w:author="stationcrew"[^>]*><w:r><w:delText xml:space="preserve">twenty</w:delText></w:r></w:del><w:r><w:t xml:space="preserve">thirty</w:t></w:r></w:ins>')
        self.assertRegex(self.change("<w:p/>", "", "New", tracked=True), r'^<w:p><w:ins [^>]*author="stationcrew"[^>]*><w:r>')
        ids = re.findall(r'w:id="(\d+)"', got)
        self.assertEqual(len(ids), len(set(ids)))

    def test_protected_signed_and_gone(self) -> None:
        data = w.make(w.p("Text"))
        for edit, fine in (("readOnly", False), ("comments", False), ("trackedChanges", True)):
            locked = with_settings(data, f'<w:documentProtection w:edit="{edit}" w:enforcement="1"/>')
            if fine:
                self.assertTrue(paragraphs.read(locked, 0)["tracked"])
            else:
                self.assertRaisesRegex(OfficeError, "protected", paragraphs.read, locked, 0)
        self.assertEqual(paragraphs.read(with_settings(data, '<w:documentProtection w:edit="readOnly" w:enforcement="0"/><w:trackRevisions w:val="false"/>'), 0), {"text": "Text", "tracked": False, "things": False})
        self.assertRaisesRegex(OfficeError, "no longer", paragraphs.read, data, 9)
        self.assertRaisesRegex(OfficeError, "can't store", paragraphs.change, data, 0, "a\0b", "Text")
        self.assertRaisesRegex(OfficeError, "someone else", paragraphs.change, data, 0, "New", "Another")
        self.assertRaisesRegex(OfficeError, "damaged", paragraphs.read, data[:300], 0)
        self.assertIs(paragraphs.change(data, 0, "Text", "Text"), data)
        with zipfile.ZipFile(io.BytesIO(paragraphs.change(data, 0, "Other", "Text"))) as new, zipfile.ZipFile(io.BytesIO(data)) as old:
            self.assertEqual([name for name in old.namelist() if old.read(name) != new.read(name)], ["word/document.xml"])


if __name__ == "__main__":
    unittest.main()
