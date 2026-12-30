"""Changing one cell of an Excel file: the cell itself, what depends on it, and that nothing else is touched."""

from __future__ import annotations

import io
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stationcrew import cells  # noqa: E402
from stationcrew import formulas  # noqa: E402
import sheets  # noqa: E402

ONE, TWO, BOOK = "xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml", "xl/workbook.xml"


def parts(data: bytes) -> dict[str, bytes]:
    pack = zipfile.ZipFile(io.BytesIO(data))
    return {name: pack.read(name) for name in pack.namelist()}


class CellTests(unittest.TestCase):
    def setUp(self) -> None:
        c = sheets.cell
        self.book = sheets.make({
            "Sales": ({1: c("A1", "Item") + c("C1", 3, 2), 2: c("A2", 6, 0, "C1*2") + c("B2", 7, 0, "A2+1"), 4: c("D4", 9, 0, "'My list'!A1"), 5: c("A5", 1, 0, "B9")}, "|<mergeCells count='1'><mergeCell ref='F1:G2'/></mergeCells>"),
            "My list": ({1: c("A1", 12, 0, "Sales!B2+5")}, ""),
        }, extra={"xl/charts/chart1.xml": b"<x/>"})

    def after(self, *change: object, book: bytes | None = None) -> dict[str, bytes]:
        """The changed parts only. Every other part has to be the same."""
        old = parts(book or self.book)
        new = parts(cells.change(book or self.book, *change))
        self.assertEqual(list(old), list(new))
        return {name: data for name, data in new.items() if data != old[name]}

    def has(self, raw: bytes, *wanted: str) -> None:
        for text in wanted:
            self.assertIn(text, raw.decode())

    def test_only_the_cell_and_what_needs_it(self) -> None:
        got = self.after("Sales", "C1", "number", 4.5)
        self.assertEqual(set(got), {ONE, TWO, BOOK})
        # It keeps its look. Formulas that need it lose their old result, also through other sheets; the others keep theirs.
        self.has(got[ONE], '<c r="C1" s="2"><v>4.5</v></c>', '<c r="A2" s="0"><f>C1*2</f></c>', '<c r="B2" s="0"><f>A2+1</f></c>', "<f>'My list'!A1</f></c>", "<f>B9</f><v>1</v>")
        self.has(got[TWO], "<f>Sales!B2+5</f></c>")
        self.has(got[BOOK], '</sheets><calcPr fullCalcOnLoad="1"/>')
        self.assertEqual(set(self.after("Sales", "A1", "text", "Thing")), {ONE})

    def test_empty_cells_and_rows(self) -> None:
        # They close themselves, and what comes right after them has to stay.
        rows = {1: '<c r="A1" s="1"/>', 2: '<c r="A2" s="2"><v>1</v></c><c r="B2" s="1"/>'}
        book = sheets.make({"One": (rows, "")})
        self.has(self.after("One", "A1", "number", 5, book=book)[ONE], '<row r="1"><c r="A1" s="1"><v>5</v></c></row><row r="2">')
        self.has(self.after("One", "B2", "number", 5, book=book)[ONE], '<v>1</v></c><c r="B2" s="1"><v>5</v></c></row></sheetData>')
        self.has(self.after("One", "C2", "number", 5, book=book)[ONE], '<c r="B2" s="1"/><c r="C2"><v>5</v></c></row></sheetData>')

    def test_values(self) -> None:
        for kind, value, wanted in (
            ("text", " <b>&\n_x000D_ ", 't="inlineStr"><is><t xml:space="preserve"> &lt;b&gt;&amp;\n_x005F_x000D_ </t></is></c>'), ("text", "00123", ">00123</t>"), ("number", 5.0, "><v>5</v></c>"),
            ("number", 0.1, "><v>0.1</v></c>"), ("bool", True, 't="b"><v>1</v></c>'), ("formula", "=SUM(D9:E9)*2", "><f>SUM(D9:E9)*2</f></c>"), ("empty", "", '<c r="C1" s="2"/>'),
        ):
            self.has(self.after("Sales", "C1", kind, value)[ONE], wanted)
        for kind, value in (("text", "x" * 32_768), ("text", "\\0".replace("\\0", chr(0))), ("number", "many"), ("number", float("nan")), ("formula", "SUM(A1;A2)")):
            with self.assertRaises(cells.CellError):
                cells.change(self.book, "Sales", "C1", kind, value)

    def test_new_places(self) -> None:
        for cell, wanted in (("B1", '</c><c r="B1"><v>1</v></c><c r="C1"'), ("Z1", '</c><c r="Z1"><v>1</v></c></row>'), ("B3", '</row><row r="3"><c r="B3"><v>1</v></c></row><row r="4">'), ("A99", '</row><row r="99"><c r="A99"><v>1</v></c></row></sheetData>')):
            self.has(self.after("Sales", cell, "number", 1)[ONE], wanted)
        self.assertEqual(self.after("Sales", "Z99", "empty"), {})
        empty = sheets.make({"Empty": ({}, "")})
        self.has(self.after("Empty", "B2", "number", 1, book=empty)[ONE], '<sheetData><row r="2"><c r="B2"><v>1</v></c></row></sheetData>')

    def swapped(self, *pairs: tuple[str, str], name: str = ONE) -> bytes:
        """The workbook with some of its text replaced."""
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as pack:
            for part, data in parts(self.book).items():
                for old, new in pairs if part == name else ():
                    self.assertIn(old, data.decode())
                    data = data.replace(old.encode(), new.encode())
                pack.writestr(part, data)
        return out.getvalue()

    def test_as_other_programs_write_it(self) -> None:
        # With a prefix, single quotes, rows that close themselves and hints about their width.
        raw = parts(self.book)[ONE].decode()
        inner = raw[raw.index("<sheetData>"):].replace("</", "</x:").replace("<", "<x:").replace("<x:/x:", "</x:")
        book = self.swapped((raw[raw.index("<sheetData>"):], inner.replace('<x:row r="4">', '<x:row r="3" spans="1:2"/><x:row r="4">')), ("<worksheet ", "<x:worksheet xmlns:x='http://schemas.openxmlformats.org/spreadsheetml/2006/main' "))
        self.has(self.after("Sales", "B3", "text", "a", book=book)[ONE], '<x:row r="3"><x:c r="B3" t="inlineStr"><x:is><x:t xml:space="preserve">a</x:t></x:is></x:c></x:row>')
        self.has(self.after("Sales", "C1", "number", 1, book=book)[ONE], '<x:c r="C1" s="2"><x:v>1</x:v></x:c>', '<x:f>C1*2</x:f></x:c>')

    def test_shared_formulas_are_written_out(self) -> None:
        book = self.swapped(('<c r="A2" s="0"><f>C1*2</f><v>6</v></c>', '<c r="A2"><f t="shared" ref="A2:A3" si="0">C1*$D$1</f><v>6</v></c>'), ('<row r="4">', '<row r="3"><c r="A3"><f t="shared" si="0"/><v>8</v></c></row><row r="4">'))
        got = self.after("Sales", "A2", "number", 1, book=book)[ONE]
        self.has(got, '<c r="A2"><v>1</v></c>', '<c r="A3"><f>C2*$D$1</f><v>8</v></c>')
        self.has(self.after("Sales", "C2", "number", 1, book=book)[ONE], '<c r="A3"><f t="shared" si="0"/></c>')

    def test_the_order_of_calculation_is_dropped(self) -> None:
        book = self.swapped(("</Relationships>", '<Relationship Id="c" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/calcChain" Target="calcChain.xml"/></Relationships>'), name="xl/_rels/workbook.xml.rels")
        out = io.BytesIO(book)
        with zipfile.ZipFile(out, "a") as pack:
            pack.writestr("xl/calcChain.xml", "<calcChain/>")
        self.assertIn("xl/calcChain.xml", parts(cells.change(out.getvalue(), "Sales", "A1", "text", "x")))
        for change in (("A2", "number", 1), ("A9", "formula", "A1")):
            new = parts(cells.change(out.getvalue(), "Sales", *change))
            self.assertNotIn("xl/calcChain.xml", new)
            self.assertNotIn(b"calcChain", new["xl/_rels/workbook.xml.rels"])

    def test_what_excel_would_not_allow(self) -> None:
        grid = '<c r="A2" s="0"><f>C1*2</f><v>6</v></c>'
        for book, change, why in (
            (self.book, ("G2", "text", "x"), "merged"), (self.book, ("C1", "formula", "B2"), "own result"), (self.book, ("C1", "formula", "C1+1"), "own result"), (self.book, ("XFE1", "number", 1), "not a cell"),
            (self.swapped(("</sheetData>", '</sheetData><sheetProtection sheet="1"/>')), ("A1", "text", "x"), "protected"),
            (self.swapped((grid, grid.replace("<f>", '<f t="array" ref="A2:A3">'))), ("A3", "number", 1), "several cells"),
            (self.swapped(("<worksheet ", "<!DOCTYPE x [<!ENTITY a 'b'>]><worksheet ")), ("A1", "text", "x"), "don't have"),
            (self.swapped(("</worksheet>", "")), ("A1", "text", "x"), "damaged"), (b"PK\x03\x04", ("A1", "text", "x"), "damaged"),
        ):
            with self.subTest(change=change, why=why), self.assertRaisesRegex(cells.CellError, why):
                cells.change(book, "Sales", *change)
        with self.assertRaisesRegex(cells.CellError, "no longer"):
            cells.change(self.book, "Gone", "A1", "text", "x")

    def test_the_names_of_table_columns(self) -> None:
        kinds = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        out = io.BytesIO(self.book)
        with zipfile.ZipFile(out, "a") as pack:
            pack.writestr("xl/worksheets/_rels/sheet1.xml.rels", f'<Relationships xmlns="x"><Relationship Id="t" Type="{kinds}/table" Target="../tables/table1.xml"/></Relationships>')
            pack.writestr("xl/tables/table1.xml", '<table ref="A1:B5" totalsRowCount="1"/>')
        for cell, good in (("A1", False), ("C1", True), ("A2", True), ("B5", False)):
            with self.subTest(cell=cell):
                if good:
                    cells.change(out.getvalue(), "Sales", cell, "number", 1)
                else:
                    self.assertRaisesRegex(cells.CellError, "in a table", cells.change, out.getvalue(), "Sales", cell, "text", "x")


class FormulaTests(unittest.TestCase):
    def test_what_excel_accepts(self) -> None:
        for text in ("SUM(A1:A3)", 'IF(A1>=2,"a""b",Sales!B2)', "'My list'!A1", "SUM(A:A,3:4)", "VLOOKUP(A1,B1:C3,2,)", "TODAY()", "-(1+2)*3%", "LOG10(5)&LOG(5)", 'COUNTIF(A1:A3,">2")', "Rate*2"):
            formulas.check(text, ["Sales", "My list"])
        for text in ("", "SUM(", "SUM()", "SUM(A1;A2)", "SUMME(A1)", "A1 B2", "1+", "Nope!A1", "IF(1)", "XFE1", "A9999999", '"abc', "SUM(A1))", "{1,2}", "List[x]", "1,2", "XLOOKUP(A1,A2,A3)", 'COUNTIF("x",1)', "[1]Sales!A1"):
            with self.subTest(text=text), self.assertRaises(formulas.FormulaError):
                formulas.check(text, ["Sales", "My list"])

    def test_which_cells_are_needed(self) -> None:
        self.assertEqual(formulas.needs("SUM($A$1:B3)+'My list'!C4"), [("", 1, 1, 3, 2), ("My list", 4, 3, 4, 3)])
        self.assertEqual(formulas.needs('"A1"&TRUE'), [])
        for text in ("INDIRECT(A1)", "Rate*2", "List[x]", "[1]Sales!A1", "One:Two!A1"):
            self.assertIsNone(formulas.needs(text), text)
        self.assertEqual(formulas.shifted('A1+$A1+A$1+Sales!$A$1&"A1"', 2, 1), 'B3+$A3+B$1+Sales!$A$1&"A1"')


if __name__ == "__main__":
    unittest.main()
