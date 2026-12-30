"""Reads Excel formulas: which cells they need, and whether Excel would accept them. It never calculates."""

from __future__ import annotations

import re

ROWS, COLUMNS = 1_048_576, 16_384
LONGEST = 8192

# How many arguments each function takes. With another number, Excel calls the whole file damaged, so nothing else is written.
_KNOWN = """
ABS:1 ACOS:1 ACOSH:1 ADDRESS:2-5 AND:1+ AREAS:1 ASIN:1 ASINH:1 ATAN:1 ATAN2:2 ATANH:1 AVEDEV:1+ AVERAGE:1+ AVERAGEA:1+ AVERAGEIF:2-3 AVERAGEIFS:3+ BIN2DEC:1 BIN2HEX:1-2
CEILING:2 CHAR:1 CHOOSE:2+ CLEAN:1 CODE:1 COLUMN:0-1 COLUMNS:1 COMBIN:2 CONCATENATE:1+ CONVERT:3 CORREL:2 COS:1 COSH:1 COUNT:1+ COUNTA:1+ COUNTBLANK:1 COUNTIF:2 COUNTIFS:2+
COVAR:2 CUMIPMT:6 CUMPRINC:6 DATE:3 DATEDIF:3 DATEVALUE:1 DAVERAGE:3 DAY:1 DAYS360:2-3 DB:4-5 DCOUNT:3 DCOUNTA:3 DDB:4-5 DEC2BIN:1-2 DEC2HEX:1-2 DEGREES:1 DEVSQ:1+ DGET:3 DMAX:3 DMIN:3
DOLLAR:1-2 DSUM:3 EDATE:2 EOMONTH:2 ERROR.TYPE:1 EVEN:1 EXACT:2 EXP:1 FACT:1 FALSE:0 FIND:2-3 FIXED:1-3 FLOOR:2 FORECAST:3 FREQUENCY:2 FV:3-5 GCD:1+ GEOMEAN:1+ GROWTH:1-4 HARMEAN:1+
HEX2DEC:1 HLOOKUP:3-4 HOUR:1 HYPERLINK:1-2 IF:2-3 IFERROR:2 INDEX:2-4 INDIRECT:1-2 INT:1 INTERCEPT:2 IPMT:4-6 IRR:1-2 ISBLANK:1 ISERR:1 ISERROR:1 ISEVEN:1 ISLOGICAL:1 ISNA:1 ISNONTEXT:1
ISNUMBER:1 ISODD:1 ISREF:1 ISTEXT:1 KURT:1+ LARGE:2 LCM:1+ LEFT:1-2 LEN:1 LINEST:1-4 LN:1 LOG:1-2 LOG10:1 LOOKUP:2-3 LOWER:1 MATCH:2-3 MAX:1+ MAXA:1+ MDETERM:1 MEDIAN:1+ MID:3 MIN:1+
MINA:1+ MINUTE:1 MINVERSE:1 MIRR:3 MMULT:2 MOD:2 MODE:1+ MONTH:1 MROUND:2 N:1 NA:0 NETWORKDAYS:2-3 NOT:1 NOW:0 NPER:3-5 NPV:2+ ODD:1 OFFSET:3-5 OR:1+ PERCENTILE:2 PERCENTRANK:2-3 PERMUT:2
PI:0 PMT:3-5 POWER:2 PPMT:4-6 PRODUCT:1+ PROPER:1 PV:3-5 QUARTILE:2 QUOTIENT:2 RADIANS:1 RAND:0 RANDBETWEEN:2 RANK:2-3 RATE:3-6 REPLACE:4 REPT:2 RIGHT:1-2 ROMAN:1-2 ROUND:2 ROUNDDOWN:2
ROUNDUP:2 ROW:0-1 ROWS:1 RSQ:2 SEARCH:2-3 SECOND:1 SIGN:1 SIN:1 SINH:1 SKEW:1+ SLN:3 SLOPE:2 SMALL:2 SQRT:1 STDEV:1+ STDEVA:1+ STDEVP:1+ SUBSTITUTE:3-4 SUBTOTAL:2+ SUM:1+ SUMIF:2-3
SUMIFS:3+ SUMPRODUCT:1+ SUMSQ:1+ SYD:4 T:1 TAN:1 TANH:1 TEXT:2 TIME:3 TIMEVALUE:1 TODAY:0 TRANSPOSE:1 TREND:1-4 TRIM:1 TRIMMEAN:2 TRUE:0 TRUNC:1-2 TYPE:1 UPPER:1 VALUE:1 VAR:1+ VARA:1+
VARP:1+ VLOOKUP:3-4 WEEKDAY:1-2 WEEKNUM:1-2 WORKDAY:2-3 XIRR:2-3 XNPV:3 YEAR:1 YEARFRAC:2-3
"""
FUNCTIONS: dict[str, tuple[int, int]] = {}
for _item in _KNOWN.split():
    _name, _, _count = _item.partition(":")
    _least, _, _most = _count.partition("-")
    FUNCTIONS[_name] = (int(_least.rstrip("+")), 255 if _count.endswith("+") else int(_most or _least))

# These only take cells there, no values of their own. Counted from 0.
CELLS = {"COUNTIF": {0}, "SUMIF": {0, 2}, "AVERAGEIF": {0, 2}, "COUNTBLANK": {0}, "ROW": {0}, "COLUMN": {0}, "AREAS": {0}, "OFFSET": {0}, "RANK": {1}, "SUBTOTAL": set(range(1, 255)), "COUNTIFS": set(range(0, 254, 2)),
         "SUMIFS": {0, *range(1, 254, 2)}, "AVERAGEIFS": {0, *range(1, 254, 2)}, **{name: {0, 2} for name in ("DAVERAGE", "DCOUNT", "DCOUNTA", "DGET", "DMAX", "DMIN", "DSUM")}}

_TOKEN = re.compile(r"""
    (?P<space>\s+)
  | (?P<string>"(?:[^"]|"")*")
  | (?P<error>\#(?:N/A|REF!|VALUE!|DIV/0!|NAME\?|NUM!|NULL!))
  | (?P<sheet>(?:'(?:[^']|'')+'|[^\W\d][\w.]*(?::[^\W\d][\w.]*)?|\[\d+\][\w.]*)!)
  | (?P<area>\$?[A-Za-z]{1,3}\$?[0-9]{1,7}(?::\$?[A-Za-z]{1,3}\$?[0-9]{1,7})?(?![\w.(!]) | \$?[A-Za-z]{1,3}:\$?[A-Za-z]{1,3}(?![\w.(!]) | \$?[0-9]{1,7}:\$?[0-9]{1,7}(?![\w.]))
  | (?P<call>[^\W\d][\w.]*\()
  | (?P<number>(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)
  | (?P<name>[^\W\d][\w.\\?]*(?:\[(?:[^\[\]]|\[[^\[\]]*\])*\])? | \[[^\[\]]*\])
  | (?P<sign><=|>=|<>|[-+*/^&=<>%(){},;@\#])
""", re.VERBOSE)
_CORNER = re.compile(r"(\$?)([A-Za-z]{0,3})(\$?)([0-9]{0,7})")

Area = tuple[str, int, int, int, int]  # sheet ("" for the formula's own), first row, first column, last row, last column. All count from 1.


class FormulaError(Exception):
    """Raised for a formula that Excel would not accept, or that can't be checked here."""


def column(name: str) -> int:
    number = 0
    for letter in name.upper():
        number = number * 26 + ord(letter) - 64
    return number


def letters(number: int) -> str:
    name = ""
    while number:
        number, rest = divmod(number - 1, 26)
        name = chr(65 + rest) + name
    return name


def place(name: str) -> tuple[int, int]:
    """"B3" as (3, 2)."""
    found = re.fullmatch(r"([A-Za-z]{1,3})([1-9][0-9]{0,6})", name)
    if not found or int(found[2]) > ROWS or column(found[1]) > COLUMNS:
        raise FormulaError(f"{name} is not a cell.")
    return int(found[2]), column(found[1])


def tokens(text: str) -> list[tuple[str, str]]:
    out, at = [], 0
    while at < len(text):
        found = _TOKEN.match(text, at)
        if not found:
            raise FormulaError(f"This formula can't be read from “{text[at:at + 20]}” on.")
        out.append((found.lastgroup or "", found[0]))
        at = found.end()
    return out


def _corners(area: str) -> tuple[int, int, int, int]:
    first, _, last = area.partition(":")
    (_, c1, _, r1), (_, c2, _, r2) = (_CORNER.fullmatch(part).groups() for part in (first, last or first))
    rows = sorted((int(r1), int(r2))) if r1 else (1, ROWS)
    columns = sorted((column(c1), column(c2))) if c1 else (1, COLUMNS)
    return rows[0], columns[0], rows[1], columns[1]


def needs(text: str) -> list[Area] | None:
    """The cells a formula reads. None when that can't be told, for example with names, tables, or addresses it makes up."""
    try:
        parts = [part for part in tokens(text) if part[0] != "space"]
    except FormulaError:
        return None
    out: list[Area] = []
    sheet = ""
    for kind, value in parts:
        if kind == "sheet":
            sheet = value[:-1].strip("'").replace("''", "'")
            if ":" in sheet or "[" in sheet:
                return None  # several sheets, or another file
        elif kind == "area":
            out.append((sheet, *_corners(value)))
            sheet = ""
        elif (kind == "name" and value.upper() not in {"TRUE", "FALSE"}) or (kind == "call" and value[:-1].upper() in {"INDIRECT", "OFFSET", "SUMIF", "AVERAGEIF"}):  # the last two read as many cells as their first range has
            return None
    return out


def shifted(text: str, down: int, right: int) -> str:
    """The same formula some cells further, as when it is filled down. Parts with a $ stay."""
    def move(part: str) -> str:
        fixed_column, name, fixed_row, number = _CORNER.fullmatch(part).groups()
        if name and not fixed_column:
            name = letters((column(name) + right - 1) % COLUMNS + 1)
        if number and not fixed_row:
            number = str((int(number) + down - 1) % ROWS + 1)
        return f"{fixed_column}{name}{fixed_row}{number}"

    return "".join(":".join(move(part) for part in value.split(":")) if kind == "area" else value for kind, value in tokens(text))


def check(text: str, sheets: list[str]) -> None:
    """Raise unless Excel would accept this formula, written without the "="."""
    parts = tokens(text)
    if len(text) > LONGEST:
        raise FormulaError("This formula is too long.")
    # A space between two cells is an operator of its own. It is so rare that it is more likely a mistake.
    parts = [part for part in parts if part[0] != "space"]
    known = {name.lower() for name in sheets}
    at = depth = 0

    def now() -> tuple[str, str]:
        return parts[at] if at < len(parts) else ("", "")

    def take(sign: str) -> bool:
        nonlocal at
        if now() == ("sign", sign):
            at += 1
            return True
        return False

    def whole() -> None:
        nonlocal at, depth
        depth += 1
        if depth > 60:
            raise FormulaError("This formula has too many levels.")
        single()
        while now()[0] == "sign" and now()[1] in {"+", "-", "*", "/", "^", "&", "=", "<", ">", "<=", ">=", "<>"}:
            at += 1
            single()
        depth -= 1

    def single() -> None:
        nonlocal at
        while now() in {("sign", "+"), ("sign", "-")}:
            at += 1
        kind, value = now()
        at += 1
        if kind == "sheet":
            name = value[:-1].strip("'").replace("''", "'")
            if name.lower() not in known:
                raise FormulaError(f"This file has no sheet called {name}.")
            kind, value = now()
            at += 1
            if kind != "area":
                raise FormulaError(f"After {name}! comes a cell, such as A1.")
        if kind == "area":
            r1, c1, r2, c2 = _corners(value)
            if not r1 or r2 > ROWS or c2 > COLUMNS:
                raise FormulaError(f"{value} is outside of a sheet.")
        elif kind == "call":
            arguments(value[:-1].upper())
        elif (kind, value) == ("sign", "("):
            whole()
            if not take(")"):
                raise FormulaError("A ) is missing in this formula.")
        elif kind == "name" and ("[" in value or "\\" in value or "?" in value):
            raise FormulaError(f"“{value}” can only be written in Excel.")
        elif kind not in {"string", "error", "number", "name"}:
            raise FormulaError("Between two values this formula needs a comma: =SUM(A1,B2)." if value == ";" else f"Something is missing before “{value}”." if value else "This formula ends too early.")
        while take("%"):
            pass

    def arguments(name: str) -> None:
        nonlocal at
        count = 0
        if not take(")"):
            count = 1
            while True:
                if now() not in {("sign", ","), ("sign", ")")}:  # an argument can be left out
                    if count - 1 in CELLS.get(name, ()) and now()[0] not in {"sheet", "area", "name"} and now()[1].upper() not in {"INDIRECT(", "OFFSET(", "INDEX("}:
                        raise FormulaError(f"Value {count} of {name} has to be cells, such as A1:A3.")
                    whole()
                if take(")"):
                    break
                if not take(","):
                    raise FormulaError("Between two values this formula needs a comma: =SUM(A1,B2)." if now()[1] == ";" else f"A ) or a comma is missing after {name}(.")
                count += 1
        if name not in FUNCTIONS:
            raise FormulaError(f"stationcrew doesn't know the function {name}. Functions have their English names here, such as SUM. Write newer ones in Excel.")
        least, most = FUNCTIONS[name]
        if not least <= count <= most:
            raise FormulaError(f"{name} needs {least if least == most else f'at least {least}' if most == 255 else f'{least} to {most}'} value{'s' if most != 1 else ''}, and has {count}.")

    whole()
    if at < len(parts):
        raise FormulaError("Between two values this formula needs a comma: =SUM(A1,B2)." if now()[1] == ";" else f"This formula can't be read from “{now()[1]}” on.")
