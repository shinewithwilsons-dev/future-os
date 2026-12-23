"""Future Sheets formula engine.

Safe (no eval): a tokenizer, a recursive-descent parser that builds a small
AST, and an evaluator. Supports A1 / $A$1 references, ranges, references
to other sheets (Sheet2!A1, 'My sheet'!A1:B3), arithmetic (+ - * / ^ %),
text joining (&), comparisons, and the common spreadsheet functions.
"""
from __future__ import annotations

import datetime as _dt
import math
import re
import statistics
from dataclasses import dataclass
from typing import Any, Callable

# ---------------------------------------------------------------------------
# Errors and helpers
# ---------------------------------------------------------------------------


class FormulaError(Exception):
    """Carries a spreadsheet error code such as #DIV/0!."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


ERRORS = ("#DIV/0!", "#REF!", "#NAME?", "#VALUE!", "#N/A", "#NUM!", "#CIRC!", "#ERROR!")


def col_to_num(col: str) -> int:
    n = 0
    for ch in col.upper():
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def num_to_col(n: int) -> str:
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def addr(row: int, col: int) -> str:
    return f"{num_to_col(col)}{row + 1}"


REF_RE = re.compile(r"^\$?([A-Za-z]{1,3})\$?(\d{1,7})$")


def parse_addr(a: str) -> tuple[int, int]:
    m = REF_RE.match(a)
    if not m:
        raise FormulaError("#REF!")
    return int(m.group(2)) - 1, col_to_num(m.group(1))


# ---------------------------------------------------------------------------
# Tokenizer
# ---------------------------------------------------------------------------
TOKEN = re.compile(r"""
    (?P<ws>\s+)
  | (?P<str>"(?:[^"]|"")*")
  | (?P<sheetref>(?:'(?:[^']|'')+'|[A-Za-z_][A-Za-z0-9_.]*)!\$?[A-Za-z]{1,3}\$?\d+(?::\$?[A-Za-z]{1,3}\$?\d+)?)
  | (?P<ref>\$?[A-Za-z]{1,3}\$?\d+(?::\$?[A-Za-z]{1,3}\$?\d+)?)(?![A-Za-z0-9_(])
  | (?P<num>\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)
  | (?P<bool>TRUE|FALSE)(?![A-Za-z0-9_(])
  | (?P<func>[A-Za-z_][A-Za-z0-9_.]*)\s*(?=\()
  | (?P<op><>|<=|>=|[-+*/^&=<>%(),:])
  | (?P<err>\#[A-Z/0!?]+)
""", re.VERBOSE | re.IGNORECASE)


@dataclass
class Tok:
    kind: str
    text: str
    pos: int


def tokenize(src: str) -> list[Tok]:
    out, i = [], 0
    while i < len(src):
        m = TOKEN.match(src, i)
        if not m:
            raise FormulaError("#ERROR!")
        kind = m.lastgroup
        if kind != "ws":
            out.append(Tok(kind, m.group(), i))
        i = m.end()
    return out


# ---------------------------------------------------------------------------
# AST
# ---------------------------------------------------------------------------
@dataclass
class Num:
    v: float


@dataclass
class Str:
    v: str


@dataclass
class Bool:
    v: bool


@dataclass
class Err:
    code: str


@dataclass
class Ref:
    sheet: str | None
    r1: int
    c1: int
    r2: int
    c2: int

    @property
    def is_range(self) -> bool:
        return (self.r1, self.c1) != (self.r2, self.c2)


@dataclass
class Unary:
    op: str
    a: Any


@dataclass
class Bin:
    op: str
    a: Any
    b: Any


@dataclass
class Call:
    name: str
    args: list


@dataclass
class Percent:
    a: Any


class Parser:
    PREC = {"=": 1, "<>": 1, "<": 1, ">": 1, "<=": 1, ">=": 1, "&": 2, "+": 3, "-": 3, "*": 4, "/": 4, "^": 5}

    def __init__(self, toks: list[Tok]) -> None:
        self.t = toks
        self.i = 0

    def peek(self) -> Tok | None:
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self, text: str | None = None) -> Tok:
        tok = self.peek()
        if tok is None or (text is not None and tok.text != text):
            raise FormulaError("#ERROR!")
        self.i += 1
        return tok

    def parse(self):
        node = self.expr(0)
        if self.peek() is not None:
            raise FormulaError("#ERROR!")
        return node

    def expr(self, min_prec: int):
        left = self.unary()
        while True:
            tok = self.peek()
            if tok is None or tok.kind != "op" or tok.text not in self.PREC:
                return left
            prec = self.PREC[tok.text]
            if prec < min_prec:
                return left
            self.i += 1
            nxt = prec if tok.text == "^" else prec + 1      # ^ is right-associative
            left = Bin(tok.text, left, self.expr(nxt))

    def unary(self):
        tok = self.peek()
        if tok is not None and tok.text in ("-", "+"):
            self.i += 1
            return Unary(tok.text, self.unary())
        return self.postfix()

    def postfix(self):
        node = self.atom()
        while self.peek() is not None and self.peek().text == "%":
            self.i += 1
            node = Percent(node)
        return node

    def atom(self):
        tok = self.take()
        k = tok.kind
        if k == "num":
            return Num(float(tok.text))
        if k == "str":
            return Str(tok.text[1:-1].replace('""', '"'))
        if k == "bool":
            return Bool(tok.text.upper() == "TRUE")
        if k == "err":
            return Err(tok.text.upper())
        if k in ("ref", "sheetref"):
            return make_ref(tok.text)
        if k == "func":
            self.take("(")
            args = []
            if self.peek() is not None and self.peek().text == ")":
                self.i += 1
                return Call(tok.text.upper(), args)
            while True:
                args.append(self.expr(0))
                t = self.take()
                if t.text == ")":
                    return Call(tok.text.upper(), args)
                if t.text != ",":
                    raise FormulaError("#ERROR!")
        if tok.text == "(":
            node = self.expr(0)
            self.take(")")
            return node
        raise FormulaError("#ERROR!")


def make_ref(text: str) -> Ref:
    sheet = None
    if "!" in text:
        sheet, text = text.rsplit("!", 1)
        if sheet.startswith("'"):
            sheet = sheet[1:-1].replace("''", "'")
    a, _, b = text.partition(":")
    r1, c1 = parse_addr(a)
    r2, c2 = parse_addr(b) if b else (r1, c1)
    return Ref(sheet, min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2))


def parse(src: str):
    return Parser(tokenize(src)).parse()


# ---------------------------------------------------------------------------
# Values
# ---------------------------------------------------------------------------
def to_num(v) -> float:
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    if v is None or v == "":
        return 0.0
    if isinstance(v, str):
        try:
            return float(v.replace(",", "").strip().rstrip("%")) / (100 if v.strip().endswith("%") else 1)
        except ValueError:
            raise FormulaError("#VALUE!") from None
    raise FormulaError("#VALUE!")


def to_str(v) -> str:
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, float):
        return fmt_general(v)
    return "" if v is None else str(v)


def to_bool(v) -> bool:
    if isinstance(v, str):
        if v.upper() in ("TRUE", "FALSE"):
            return v.upper() == "TRUE"
        raise FormulaError("#VALUE!")
    return bool(to_num(v))


def fmt_general(v: float) -> str:
    if v == int(v) and abs(v) < 1e15:
        return str(int(v))
    return f"{v:.10g}"


def flatten(args) -> list:
    out = []
    for a in args:
        if isinstance(a, list):
            for row in a:
                out.extend(row)
        else:
            out.append(a)
    return out


def numbers(args) -> list[float]:
    """Numbers from arguments: ranges skip text/blank cells, like other spreadsheets."""
    out = []
    for a in args:
        if isinstance(a, list):
            out += [float(x) for row in a for x in row if isinstance(x, (int, float)) and not isinstance(x, bool)]
        else:
            out.append(to_num(a))
    return out


def _criteria(crit) -> Callable[[Any], bool]:
    if isinstance(crit, (int, float)) and not isinstance(crit, bool):
        return lambda v: isinstance(v, (int, float)) and float(v) == float(crit)
    s = to_str(crit)
    m = re.match(r"^(<=|>=|<>|<|>|=)?(.*)$", s)
    op, val = m.group(1) or "=", m.group(2)
    try:
        num = float(val)
        isnum = True
    except ValueError:
        isnum = False
    if not isnum:
        pat = re.compile("^" + re.escape(val).replace(r"\*", ".*").replace(r"\?", ".") + "$", re.I)
        if op == "=":
            return lambda v: bool(pat.match(to_str(v)))
        if op == "<>":
            return lambda v: not pat.match(to_str(v))
    ops = {"=": lambda a, b: a == b, "<>": lambda a, b: a != b, "<": lambda a, b: a < b,
           ">": lambda a, b: a > b, "<=": lambda a, b: a <= b, ">=": lambda a, b: a >= b}

    def test(v):
        if isnum:
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                return op == "<>"
            return ops[op](float(v), num)
        return ops[op](to_str(v).lower(), val.lower())
    return test


def _if_range(rng, crit, sum_rng=None):
    if not isinstance(rng, list):
        rng = [[rng]]
    test = _criteria(crit)
    srng = sum_rng if isinstance(sum_rng, list) else rng
    out = []
    for r, row in enumerate(rng):
        for c, v in enumerate(row):
            if test(v):
                try:
                    out.append(srng[r][c])
                except IndexError:
                    pass
    return out


def _nums(vals) -> list[float]:
    return [float(v) for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool)]


def _round(x, d=0, mode=0):
    x, d = to_num(x), int(to_num(d))
    f = 10 ** d
    if mode == 1:
        return math.ceil(abs(x) * f) / f * (1 if x >= 0 else -1)
    if mode == -1:
        return math.floor(abs(x) * f) / f * (1 if x >= 0 else -1)
    return math.floor(abs(x) * f + 0.5) / f * (1 if x >= 0 else -1)    # half away from zero


def _vlookup(key, table, col, approx=True):
    if not isinstance(table, list):
        raise FormulaError("#N/A")
    col = int(to_num(col)) - 1
    if col < 0 or col >= len(table[0]):
        raise FormulaError("#REF!")
    approx = to_bool(approx)
    best = None
    for row in table:
        v = row[0]
        if not approx:
            if (isinstance(v, str) and isinstance(key, str) and v.lower() == key.lower()) or v == key or \
                    (isinstance(v, (int, float)) and isinstance(key, (int, float)) and float(v) == float(key)):
                return row[col]
        else:
            try:
                if isinstance(v, (int, float)) and to_num(v) <= to_num(key):
                    best = row
            except FormulaError:
                pass
    if best is None:
        raise FormulaError("#N/A")
    return best[col]


def _serial(d: _dt.date) -> float:
    return float((d - _dt.date(1899, 12, 30)).days)


FUNCS: dict[str, Callable] = {
    "SUM": lambda *a: sum(numbers(a)),
    "AVERAGE": lambda *a: (lambda n: sum(n) / len(n) if n else (_ for _ in ()).throw(FormulaError("#DIV/0!")))(numbers(a)),
    "MIN": lambda *a: min(numbers(a), default=0.0),
    "MAX": lambda *a: max(numbers(a), default=0.0),
    "COUNT": lambda *a: float(len(numbers([x for x in a if isinstance(x, list)]) +
                                  [x for x in a if not isinstance(x, list) and isinstance(x, (int, float))])),
    "COUNTA": lambda *a: float(sum(1 for v in flatten(a) if v not in (None, ""))),
    "COUNTBLANK": lambda *a: float(sum(1 for v in flatten(a) if v in (None, ""))),
    "PRODUCT": lambda *a: math.prod(numbers(a)),
    "MEDIAN": lambda *a: statistics.median(numbers(a)),
    "STDEV": lambda *a: statistics.stdev(numbers(a)),
    "ROUND": lambda x, d=0: _round(x, d),
    "ROUNDUP": lambda x, d=0: _round(x, d, 1),
    "ROUNDDOWN": lambda x, d=0: _round(x, d, -1),
    "INT": lambda x: float(math.floor(to_num(x))),
    "ABS": lambda x: abs(to_num(x)),
    "SQRT": lambda x: math.sqrt(to_num(x)) if to_num(x) >= 0 else (_ for _ in ()).throw(FormulaError("#NUM!")),
    "POWER": lambda x, y: to_num(x) ** to_num(y),
    "MOD": lambda x, y: math.fmod(to_num(x), to_num(y)) if to_num(y) else (_ for _ in ()).throw(FormulaError("#DIV/0!")),
    "PI": lambda: math.pi,
    "IF": None,          # lazy: handled in evaluator
    "IFERROR": None,     # lazy
    "AND": lambda *a: all(to_bool(v) for v in flatten(a) if v not in (None, "")),
    "OR": lambda *a: any(to_bool(v) for v in flatten(a) if v not in (None, "")),
    "NOT": lambda x: not to_bool(x),
    "CONCAT": lambda *a: "".join(to_str(v) for v in flatten(a)),
    "CONCATENATE": lambda *a: "".join(to_str(v) for v in flatten(a)),
    "LEN": lambda s: float(len(to_str(s))),
    "UPPER": lambda s: to_str(s).upper(),
    "LOWER": lambda s: to_str(s).lower(),
    "PROPER": lambda s: to_str(s).title(),
    "TRIM": lambda s: " ".join(to_str(s).split()),
    "LEFT": lambda s, n=1: to_str(s)[: int(to_num(n))],
    "RIGHT": lambda s, n=1: to_str(s)[-int(to_num(n)):] if int(to_num(n)) else "",
    "MID": lambda s, st, n: to_str(s)[int(to_num(st)) - 1: int(to_num(st)) - 1 + int(to_num(n))],
    "TODAY": lambda: _serial(_dt.date.today()),
    "NOW": lambda: _serial(_dt.date.today()) + (_dt.datetime.now() - _dt.datetime.combine(_dt.date.today(), _dt.time())).seconds / 86400,
    "DATE": lambda y, m, d: _serial(_dt.date(int(to_num(y)), int(to_num(m)), 1)) + to_num(d) - 1,
    "SUMIF": lambda rng, crit, srng=None: sum(_nums(_if_range(rng, crit, srng))),
    "COUNTIF": lambda rng, crit: float(len(_if_range(rng, crit))),
    "AVERAGEIF": lambda rng, crit, srng=None: (lambda n: sum(n) / len(n) if n else (_ for _ in ()).throw(FormulaError("#DIV/0!")))(
        _nums(_if_range(rng, crit, srng))),
    "VLOOKUP": _vlookup,
}


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------
class Evaluator:
    """get(sheet, row, col) -> computed value of a cell (may recurse)."""

    def __init__(self, get: Callable[[str | None, int, int], Any]) -> None:
        self.get = get

    def run(self, node):
        try:
            v = self.ev(node)
        except FormulaError as e:
            return e.code
        except (ZeroDivisionError,):
            return "#DIV/0!"
        except (OverflowError, ValueError, statistics.StatisticsError):
            return "#NUM!"
        except RecursionError:
            return "#CIRC!"
        if isinstance(v, list):                       # =A1:A3 shows the first value
            v = v[0][0] if v and v[0] else None
        if isinstance(v, str) and v in ERRORS:
            return v
        return 0.0 if v is None else v

    def ev(self, n):
        if isinstance(n, Num):
            return n.v
        if isinstance(n, Str):
            return n.v
        if isinstance(n, Bool):
            return n.v
        if isinstance(n, Err):
            raise FormulaError(n.code)
        if isinstance(n, Ref):
            if n.is_range:
                if (n.r2 - n.r1 + 1) * (n.c2 - n.c1 + 1) > 1_000_000:
                    raise FormulaError("#NUM!")
                return [[self._cell(n.sheet, r, c) for c in range(n.c1, n.c2 + 1)] for r in range(n.r1, n.r2 + 1)]
            return self._cell(n.sheet, n.r1, n.c1)
        if isinstance(n, Unary):
            v = to_num(self.ev(n.a))
            return -v if n.op == "-" else v
        if isinstance(n, Percent):
            return to_num(self.ev(n.a)) / 100
        if isinstance(n, Bin):
            return self._bin(n)
        if isinstance(n, Call):
            return self._call(n)
        raise FormulaError("#ERROR!")

    def _cell(self, sheet, r, c):
        v = self.get(sheet, r, c)
        if isinstance(v, str) and v in ERRORS:
            raise FormulaError(v)
        return v

    def _bin(self, n: Bin):
        a, b = self.ev(n.a), self.ev(n.b)
        if isinstance(a, list):
            a = a[0][0] if a and a[0] else None
        if isinstance(b, list):
            b = b[0][0] if b and b[0] else None
        op = n.op
        if op == "&":
            return to_str(a) + to_str(b)
        if op in ("=", "<>", "<", ">", "<=", ">="):
            if isinstance(a, str) or isinstance(b, str):
                x, y = to_str(a).lower(), to_str(b).lower()
                if not (isinstance(a, str) and isinstance(b, str)) and op not in ("=", "<>"):
                    x, y = (0 if not isinstance(a, str) else 1), (0 if not isinstance(b, str) else 1)
            else:
                x, y = to_num(a), to_num(b)
            return {"=": x == y, "<>": x != y, "<": x < y, ">": x > y, "<=": x <= y, ">=": x >= y}[op]
        x, y = to_num(a), to_num(b)
        if op == "+":
            return x + y
        if op == "-":
            return x - y
        if op == "*":
            return x * y
        if op == "/":
            if y == 0:
                raise FormulaError("#DIV/0!")
            return x / y
        if op == "^":
            return x ** y
        raise FormulaError("#ERROR!")

    def _call(self, n: Call):
        name = n.name
        if name == "IF":
            if not 1 <= len(n.args) <= 3:
                raise FormulaError("#VALUE!")
            cond = to_bool(self._scalar(self.ev(n.args[0])))
            if cond:
                return self.ev(n.args[1]) if len(n.args) > 1 else True
            return self.ev(n.args[2]) if len(n.args) > 2 else False
        if name == "IFERROR":
            try:
                v = self.ev(n.args[0])
                if isinstance(v, str) and v in ERRORS:
                    raise FormulaError(v)
                return v
            except (FormulaError, ZeroDivisionError, ValueError):
                return self.ev(n.args[1])
        fn = FUNCS.get(name)
        if fn is None:
            raise FormulaError("#NAME?")
        args = [self.ev(a) for a in n.args]
        try:
            v = fn(*args)
        except TypeError:
            raise FormulaError("#VALUE!") from None
        if isinstance(v, bool) or isinstance(v, str):
            return v
        if isinstance(v, (int, float)):
            if math.isnan(v) or math.isinf(v):
                raise FormulaError("#NUM!")
            return float(v)
        return v

    @staticmethod
    def _scalar(v):
        if isinstance(v, list):
            return v[0][0] if v and v[0] else None
        return v


# ---------------------------------------------------------------------------
# Moving formulas (fill down / copy-paste keep relative references relative)
# ---------------------------------------------------------------------------
_SHIFT_RE = re.compile(r"""("(?:[^"]|"")*")|((?:'(?:[^']|'')+'!|[A-Za-z_][A-Za-z0-9_.]*!)?)(\$?)([A-Za-z]{1,3})(\$?)(\d{1,7})(?![A-Za-z0-9_(])""")


def shift_formula(src: str, drow: int, dcol: int) -> str:
    """Adjust relative references in '=...' by (drow, dcol); $-locked parts stay."""
    if not src.startswith("="):
        return src

    def rep(m):
        if m.group(1):
            return m.group(1)
        sheet, dc, col, dr, row = m.group(2), m.group(3), m.group(4), m.group(5), m.group(6)
        if col.upper() in ("TRUE", "FALSE"):
            return m.group(0)
        c = col_to_num(col) + (0 if dc else dcol)
        r = int(row) - 1 + (0 if dr else drow)
        if c < 0 or r < 0:
            return "#REF!"
        return f"{sheet}{dc}{num_to_col(c)}{dr}{r + 1}"
    return "=" + _SHIFT_RE.sub(rep, src[1:])


_ADJ_RE = re.compile(r"""("(?:[^"]|"")*")|((?:'(?:[^']|'')+'!|[A-Za-z_][A-Za-z0-9_.]*!)?)"""
                     r"""(\$?[A-Za-z]{1,3}\$?\d{1,7})(?::(\$?[A-Za-z]{1,3}\$?\d{1,7}))?(?![A-Za-z0-9_(])""")
_PART_RE = re.compile(r"(\$?)([A-Za-z]{1,3})(\$?)(\d{1,7})")


def adjust_refs(src: str, sheet_name: str, same_sheet: bool, axis: str, at: int, n: int) -> str:
    """Rows/columns were inserted (n > 0) or deleted (n < 0) at index `at` on
    sheet `sheet_name`; rewrite references in `src` to follow their cells.
    Ranges shrink when some of their rows/columns are deleted."""

    def pos(part):
        m = _PART_RE.fullmatch(part)
        dc, col, dr, row = m.groups()
        return dc, col_to_num(col), dr, int(row) - 1

    def build(dc, c, dr, r):
        return f"{dc}{num_to_col(c)}{dr}{r + 1}"

    def move(v, end):
        if n > 0:
            return v + n if v >= at else v
        lo, hi = at, at - n                     # deleted [lo, hi)
        if v < lo:
            return v
        if v >= hi:
            return v + n
        return None if not end else lo - 1     # inside the deleted block

    def rep(m):
        if m.group(1):
            return m.group(1)
        sheet, a, b = m.group(2), m.group(3), m.group(4)
        if a.upper() in ("TRUE", "FALSE"):
            return m.group(0)
        named = sheet[:-1].strip("'").replace("''", "'") if sheet else None
        if (named is None and not same_sheet) or (named is not None and named.lower() != sheet_name.lower()):
            return m.group(0)
        p1 = list(pos(a))
        p2 = list(pos(b)) if b else None
        idx = 3 if axis == "row" else 1
        if p2 is None:
            v = move(p1[idx], False)
            if v is None:
                return "#REF!"
            p1[idx] = v
            return sheet + build(*p1)
        v1 = move(p1[idx], False)
        v2 = move(p2[idx], True)
        if v1 is None:                         # start deleted: range starts after the gap
            v1 = at
        if v2 is None or v2 < v1:
            return "#REF!"
        p1[idx], p2[idx] = v1, v2
        return sheet + build(*p1) + ":" + build(*p2)
    return "=" + _ADJ_RE.sub(rep, src[1:])


FUNCTION_HELP = {
    "SUM": "SUM(range) adds numbers", "AVERAGE": "AVERAGE(range) mean of numbers",
    "MIN": "MIN(range) smallest", "MAX": "MAX(range) largest", "COUNT": "COUNT(range) how many numbers",
    "COUNTA": "COUNTA(range) how many non-empty cells", "IF": "IF(test, if_true, if_false)",
    "ROUND": "ROUND(number, digits)", "SUMIF": "SUMIF(range, criteria, [sum_range])",
    "COUNTIF": "COUNTIF(range, criteria)", "AVERAGEIF": "AVERAGEIF(range, criteria, [average_range])",
    "VLOOKUP": "VLOOKUP(key, table, column, [approximate])", "IFERROR": "IFERROR(value, value_if_error)",
    "CONCAT": "CONCAT(text1, text2, ...)", "LEFT": "LEFT(text, n)", "RIGHT": "RIGHT(text, n)",
    "MID": "MID(text, start, n)", "LEN": "LEN(text)", "UPPER": "UPPER(text)", "LOWER": "LOWER(text)",
    "TODAY": "TODAY() today's date", "NOW": "NOW() date and time", "AND": "AND(a, b, ...)", "OR": "OR(a, b, ...)",
    "MEDIAN": "MEDIAN(range)", "PRODUCT": "PRODUCT(range)", "ABS": "ABS(number)", "SQRT": "SQRT(number)",
    "MOD": "MOD(number, divisor)", "POWER": "POWER(number, power)", "INT": "INT(number)",
}
