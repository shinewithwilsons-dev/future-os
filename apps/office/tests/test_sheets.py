import pytest

from future_office import formula as F
from future_office.workbook import Workbook, format_value


def wb_with(cells, sheet=0):
    wb = Workbook()
    for a, v in cells.items():
        r, c = F.parse_addr(a)
        wb.set_raw(sheet, r, c, v)
    return wb


def val(wb, a, si=0):
    r, c = F.parse_addr(a)
    return wb.value(si, r, c)


def test_arithmetic_and_precedence():
    wb = wb_with({"A1": "2", "A2": "3", "A3": "=A1+A2*4", "A4": "=(A1+A2)*4", "A5": "=2^3^2", "A6": "=-A1^2",
                  "A7": "=50%*A2", "A8": "=A1&\"x\"&A2"})
    assert val(wb, "A3") == 14 and val(wb, "A4") == 20 and val(wb, "A5") == 512
    assert val(wb, "A6") == 4      # spreadsheet rule: unary minus binds tighter
    assert val(wb, "A7") == 1.5 and val(wb, "A8") == "2x3"


def test_functions():
    wb = wb_with({"A1": "10", "A2": "20", "A3": "hello", "A4": "", "A5": "30",
                  "B1": "=SUM(A1:A5)", "B2": "=AVERAGE(A1:A5)", "B3": "=COUNT(A1:A5)", "B4": "=COUNTA(A1:A5)",
                  "B5": "=IF(A1>5,\"big\",\"small\")", "B6": "=ROUND(2.675, 2)", "B7": "=MAX(A1:A5)-MIN(A1:A5)",
                  "B8": "=SUMIF(A1:A5,\">15\")", "B9": "=COUNTIF(A1:A5,\"h*\")", "B10": "=UPPER(LEFT(A3,3))",
                  "B11": "=IFERROR(1/0,\"oops\")", "B12": "=AND(A1>1,A2>1)"})
    assert val(wb, "B1") == 60 and val(wb, "B2") == 20 and val(wb, "B3") == 3 and val(wb, "B4") == 4
    assert val(wb, "B5") == "big" and val(wb, "B6") == 2.68 and val(wb, "B7") == 20
    assert val(wb, "B8") == 50 and val(wb, "B9") == 1 and val(wb, "B10") == "HEL"
    assert val(wb, "B11") == "oops" and val(wb, "B12") is True


def test_vlookup_and_cross_sheet():
    wb = wb_with({"A1": "apple", "B1": "1.2", "A2": "pear", "B2": "0.8"})
    wb.add_sheet("Prices 2")
    wb.set_raw(1, 0, 0, "=VLOOKUP(\"pear\",Sheet1!A1:B2,2,FALSE)")
    wb.set_raw(1, 0, 1, "='Prices 2'!A1*10")
    assert val(wb, "A1", 1) == 0.8 and val(wb, "B1", 1) == 8


def test_errors():
    wb = wb_with({"A1": "=1/0", "A2": "=NOPE(1)", "A3": "=A3+1", "A4": "=A1+1", "A5": "=\"a\"*2", "A6": "=SUM(",
                  "A7": "=Missing!A1"})
    assert val(wb, "A1") == "#DIV/0!" and val(wb, "A2") == "#NAME?" and val(wb, "A3") == "#CIRC!"
    assert val(wb, "A4") == "#DIV/0!" and val(wb, "A5") == "#VALUE!" and val(wb, "A6") == "#ERROR!"
    assert val(wb, "A7") == "#REF!"


def test_recalc_after_edit():
    wb = wb_with({"A1": "1", "A2": "=A1*2"})
    assert val(wb, "A2") == 2
    wb.set_raw(0, 0, 0, "5")
    assert val(wb, "A2") == 10


def test_shift_formula():
    assert F.shift_formula("=A1+$B$2+C$3+$D4", 2, 1) == "=B3+$B$2+D$3+$D6"
    assert F.shift_formula("=SUM(A1:A3)&\"A1\"", 1, 0) == "=SUM(A2:A4)&\"A1\""
    assert F.shift_formula("=A1", -1, 0) == "=#REF!"


def test_insert_delete_rows_keep_formulas():
    wb = wb_with({"A1": "1", "A2": "2", "A3": "=SUM(A1:A2)"})
    wb.insert_rows(0, 1)                    # new row 2
    assert wb.raw(0, 3, 0) == "=SUM(A1:A3)" and val(wb, "A4") == 3
    wb.delete_rows(0, 0)                    # delete row 1
    assert val(wb, "A3") == 2


def test_formats():
    assert format_value(1234.5, {"fmt": "currency"}) == "£1,234.50"
    assert format_value(0.256, {"fmt": "percent", "decimals": 1}) == "25.6%"
    assert format_value(45000.0, {"fmt": "date"}) == "15/03/2023"
    assert format_value(3.0, {}) == "3"


def test_literals():
    wb = wb_with({"A1": "£1,200", "A2": "15%", "A3": "21/12/2026", "A4": "'007", "A5": "=A1*A2"})
    assert val(wb, "A1") == 1200 and val(wb, "A2") == 0.15 and val(wb, "A4") == "007"
    assert val(wb, "A5") == 180
    assert format_value(val(wb, "A3"), {"fmt": "date"}) == "21/12/2026"


def test_sort():
    wb = wb_with({"A1": "pear", "B1": "3", "A2": "apple", "B2": "1", "A3": "fig", "B3": "2"})
    wb.sort_rows(0, 0, 2, 0, 1, 1)
    assert [wb.raw(0, r, 0) for r in range(3)] == ["apple", "fig", "pear"]
    wb.sort_rows(0, 0, 2, 0, 1, 0, descending=True)
    assert [wb.raw(0, r, 0) for r in range(3)] == ["pear", "fig", "apple"]


@pytest.mark.parametrize("ext", [".mysheet", ".xlsx", ".csv"])
def test_file_roundtrip(tmp_path, ext):
    wb = wb_with({"A1": "Item", "B1": "Cost", "A2": "Tea", "B2": "2.5", "A3": "Cake", "B3": "3", "B4": "=SUM(B2:B3)"})
    wb.set_style(0, 0, 0, bold=True, bg="#ffe0cc")
    wb.set_style(0, 3, 1, fmt="currency")
    p = tmp_path / f"t{ext}"
    wb.save(p)
    wb2 = Workbook.load(p)
    assert val(wb2, "B4") == 5.5
    if ext != ".csv":
        assert wb2.raw(0, 3, 1) == "=SUM(B2:B3)"
        assert wb2.style(0, 0, 0).get("bold") and wb2.style(0, 0, 0).get("bg") == "#ffe0cc"
        assert wb2.display(0, 3, 1) == "£5.50"
