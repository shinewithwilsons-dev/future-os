import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QItemSelection, QItemSelectionModel  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from future_office.sheets import Sheets  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def select(w, r1, c1, r2, c2):
    sm = w.table.selectionModel()
    sel = QItemSelection(w.model.index(r1, c1), w.model.index(r2, c2))
    sm.select(sel, QItemSelectionModel.ClearAndSelect)
    w.table.setCurrentIndex(w.model.index(r1, c1)) if False else None


def test_edit_autosum_undo_copy_paste(app, tmp_path):
    w = Sheets()
    w.set_cells([(0, 0, "5"), (1, 0, "7")])
    w.table.setCurrentIndex(w.model.index(2, 0))
    w.auto("SUM")
    assert w.wb.raw(0, 2, 0) == "=SUM(A1:A2)" and w.model.index(2, 0).data() == "12"
    w.undo.undo()
    assert w.wb.raw(0, 2, 0) == ""
    w.undo.redo()
    assert w.wb.value(0, 2, 0) == 12
    # copy A3 to B3: formula shifts to =SUM(B1:B2)
    w.table.setCurrentIndex(w.model.index(2, 0))
    select(w, 2, 0, 2, 0)
    w.copy()
    w.table.setCurrentIndex(w.model.index(2, 1))
    w.paste()
    assert w.wb.raw(0, 2, 1) == "=SUM(B1:B2)"
    p = tmp_path / "b.mysheet"
    assert w.write(p) and w.undo.isClean()
    w2 = Sheets(str(p))
    assert w2.wb.value(0, 2, 0) == 12
    w.close(); w2.close()


def test_structure_format_sort(app):
    w = Sheets()
    w.set_cells([(0, 0, "Name"), (1, 0, "pear"), (2, 0, "apple"), (0, 1, "Qty"), (1, 1, "3"), (2, 1, "1"),
                 (3, 1, "=SUM(B2:B3)")])
    select(w, 0, 0, 0, 1)
    w.style_sel(bold=True)
    w.table.setCurrentIndex(w.model.index(1, 1))
    select(w, 0, 0, 2, 1)
    w.sort(False)                                  # header row stays put
    assert [w.wb.raw(0, r, 0) for r in range(3)] == ["Name", "apple", "pear"]
    select(w, 1, 0, 1, 0)
    w.structure("insert_rows")
    assert w.wb.raw(0, 4, 1) == "=SUM(B3:B4)" and w.wb.value(0, 4, 1) == 4
    w.undo.setClean(); w.close()


def test_chart_dialog(app):
    w = Sheets()
    w.set_cells([(0, 0, "Month"), (0, 1, "Sales"), (1, 0, "Jan"), (1, 1, "10"), (2, 0, "Feb"), (2, 1, "14")])
    select(w, 0, 0, 2, 1)
    for kind in ("column", "bar", "line", "pie"):
        w.chart(kind)
        d, view = w._last_chart
        assert view.chart().series()
        d.close()
    w.undo.setClean(); w.close()
