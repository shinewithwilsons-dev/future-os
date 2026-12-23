"""Future Sheets: the Future Office spreadsheet."""
from __future__ import annotations

import copy
import html
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import look as _look
from PySide6.QtCharts import (QBarCategoryAxis, QBarSeries, QBarSet, QChart, QChartView, QHorizontalBarSeries,
                              QLineSeries, QPieSeries, QValueAxis)
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import (QAction, QBrush, QColor, QFont, QKeySequence, QPainter, QPageLayout, QTextDocument,
                           QUndoCommand, QUndoStack)
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QColorDialog, QComboBox, QDialog,
                               QDialogButtonBox, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QInputDialog,
                               QLabel, QLineEdit, QListWidget, QMainWindow, QMenu, QMessageBox, QPushButton,
                               QStatusBar, QStyledItemDelegate, QTabBar, QTableView, QTabWidget,
                               QVBoxLayout, QWidget)

from . import formula as F
from .workbook import SheetFileError, Workbook
from .writer import Group, big, icon, row, small, tab_page

APP = "Future Sheets"
ACCENT = "#2e7d32"
ROWS, COLS = 1000, 52
FILTERS = "Future Sheets workbook (*.mysheet);;Excel workbook (*.xlsx);;CSV (*.csv)"
OPEN_FILTERS = "Spreadsheets (*.mysheet *.xlsx *.xlsm *.ods *.xls *.csv *.tsv);;" + FILTERS


# ---------------------------------------------------------------------------
# Undo
# ---------------------------------------------------------------------------
class Snapshot(QUndoCommand):
    """Before/after copies of one sheet's cells (and widths): simple and exact."""

    def __init__(self, win: "Sheets", si: int, label: str, before) -> None:
        super().__init__(label)
        self.win, self.si = win, si
        self.before = before
        self.after = copy.deepcopy(win.wb.sheets[si])
        self.first = True

    def redo(self) -> None:
        if self.first:
            self.first = False
            return
        self.win.wb.sheets[self.si] = copy.deepcopy(self.after)
        self.win.refresh()

    def undo(self) -> None:
        self.win.wb.sheets[self.si] = copy.deepcopy(self.before)
        self.win.refresh()


# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------
class SheetModel(QAbstractTableModel):
    def __init__(self, win: "Sheets") -> None:
        super().__init__()
        self.win = win

    @property
    def si(self) -> int:
        return self.win.si

    def rowCount(self, _p=QModelIndex()) -> int:
        return max(ROWS, self.win.wb.sheets[self.si].extent()[0] + 50)

    def columnCount(self, _p=QModelIndex()) -> int:
        return max(COLS, self.win.wb.sheets[self.si].extent()[1] + 10)

    def headerData(self, s, orient, role=Qt.DisplayRole):
        if role == Qt.DisplayRole:
            return F.num_to_col(s) if orient == Qt.Horizontal else str(s + 1)
        return None

    def data(self, idx: QModelIndex, role=Qt.DisplayRole):
        if not idx.isValid():
            return None
        wb, si, r, c = self.win.wb, self.si, idx.row(), idx.column()
        if role == Qt.DisplayRole:
            return wb.display(si, r, c)
        if role == Qt.EditRole:
            return wb.raw(si, r, c)
        st = wb.style(si, r, c)
        if role == Qt.FontRole and (st.get("bold") or st.get("italic") or st.get("underline") or st.get("size")):
            f = QFont(self.win.table.font())
            f.setBold(bool(st.get("bold")))
            f.setItalic(bool(st.get("italic")))
            f.setUnderline(bool(st.get("underline")))
            if st.get("size"):
                f.setPointSizeF(float(st["size"]))
            return f
        if role == Qt.ForegroundRole:
            v = wb.value(si, r, c)
            if isinstance(v, str) and v in F.ERRORS:
                return QBrush(QColor("#c62828"))
            if st.get("fg"):
                return QBrush(QColor(st["fg"]))
            if isinstance(v, float) and v < 0 and st.get("fmt") == "currency":
                return QBrush(QColor("#c62828"))
        if role == Qt.BackgroundRole and st.get("bg"):
            return QBrush(QColor(st["bg"]))
        if role == Qt.TextAlignmentRole:
            al = st.get("align")
            h = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight}.get(al)
            if h is None:
                v = wb.value(si, r, c)
                h = Qt.AlignRight if isinstance(v, (int, float)) and not isinstance(v, bool) else \
                    Qt.AlignHCenter if isinstance(v, bool) or (isinstance(v, str) and v in F.ERRORS) else Qt.AlignLeft
            return int(h | Qt.AlignVCenter)
        if role == Qt.ToolTipRole:
            raw = wb.raw(si, r, c)
            return raw if raw.startswith("=") else None
        return None

    def flags(self, idx):
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable

    def setData(self, idx, value, role=Qt.EditRole) -> bool:
        if role != Qt.EditRole:
            return False
        self.win.set_cells([(idx.row(), idx.column(), str(value))], "Edit cell")
        return True


class Delegate(QStyledItemDelegate):
    """Cell editor that shows the formula, not its result."""

    def setEditorData(self, editor, idx) -> None:
        editor.setText(idx.data(Qt.EditRole) or "")


class Table(QTableView):
    def __init__(self, win: "Sheets") -> None:
        super().__init__()
        self.win = win

    def keyPressEvent(self, e) -> None:
        k = e.key()
        if k in (Qt.Key_Delete, Qt.Key_Backspace) and self.state() != QAbstractItemView.EditingState:
            self.win.clear_contents()
            return
        if k in (Qt.Key_Return, Qt.Key_Enter) and self.state() != QAbstractItemView.EditingState:
            self.win.move(1 if not e.modifiers() & Qt.ShiftModifier else -1, 0)
            return
        if k == Qt.Key_Tab:
            self.win.move(0, 1)
            return
        if k == Qt.Key_Backtab:
            self.win.move(0, -1)
            return
        super().keyPressEvent(e)

    def closeEditor(self, editor, hint) -> None:
        super().closeEditor(editor, hint)
        if hint in (QStyledItemDelegate.EditNextItem,):
            self.win.move(0, 1)
        elif hint == QStyledItemDelegate.SubmitModelCache or hint == QStyledItemDelegate.NoHint:
            pass


# ---------------------------------------------------------------------------
# Window
# ---------------------------------------------------------------------------
class Sheets(QMainWindow):
    count = 0

    def __init__(self, path: str | None = None) -> None:
        super().__init__()
        Sheets.count += 1
        self.untitled = f"Book{Sheets.count}"
        self.path: Path | None = None
        self.wb = Workbook()
        self.si = 0
        self.undo = QUndoStack(self)
        self.undo.cleanChanged.connect(lambda _c: self._title())
        self.clip: tuple[int, int, list[list[str]]] | None = None

        self.table = Table(self)
        self.model = SheetModel(self)
        self.table.setModel(self.model)
        self.table.setItemDelegate(Delegate(self.table))
        self.table.horizontalHeader().setDefaultSectionSize(88)
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed |
                                   QAbstractItemView.AnyKeyPressed)
        self.table.selectionModel().currentChanged.connect(lambda *_: self._sync())
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._stats())
        self.table.horizontalHeader().sectionResized.connect(self._col_resized)

        central = QWidget()
        v = QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(self._quick_bar())
        v.addWidget(self._ribbon())
        v.addWidget(self._formula_bar())
        v.addWidget(self.table, 1)
        v.addWidget(self._sheet_tabs())
        self.setCentralWidget(central)
        self._status()
        self._shortcuts()
        self._style()
        self.resize(1200, 720)
        if path:
            self.open_path(Path(path))
        self.refresh()
        self.table.setCurrentIndex(self.model.index(0, 0))

    # ---- chrome ----------------------------------------------------------
    def _quick_bar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("titlebar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(8, 2, 8, 2)
        logo = QLabel("S")
        logo.setObjectName("logo")
        logo.setFixedSize(22, 22)
        logo.setAlignment(Qt.AlignCenter)
        h.addWidget(logo)
        h.addWidget(small("💾", self.save, "Save (Ctrl+S)", ic=icon("document-save")))
        h.addWidget(small("↶", self.undo.undo, "Undo (Ctrl+Z)", ic=icon("edit-undo")))
        h.addWidget(small("↷", self.undo.redo, "Redo (Ctrl+Y)", ic=icon("edit-redo")))
        h.addStretch()
        self.title_lab = QLabel()
        h.addWidget(self.title_lab)
        h.addStretch()
        h.addWidget(QLabel(os.environ.get("USER", "").capitalize()))
        return bar

    def _title(self) -> None:
        name = self.path.name if self.path else self.untitled
        t = f"{name}{'' if self.undo.isClean() else '*'} - {APP}"
        self.setWindowTitle(t)
        self.title_lab.setText(t)

    def _ribbon(self) -> QWidget:
        self.tabs = QTabWidget()
        self.tabs.setObjectName("ribbon")
        self.tabs.setDocumentMode(True)
        self.tabs.setFixedHeight(122)
        fb = QPushButton("FILE")
        fb.setObjectName("filebtn")
        m = QMenu(self)
        for text, key, slot in (("New", QKeySequence.New, self.new), ("Open…", QKeySequence.Open, self.open),
                                ("Save", QKeySequence.Save, self.save), ("Save As…", QKeySequence("Ctrl+Shift+S"), self.save_as),
                                (None, None, None), ("Export as PDF…", None, self.export_pdf),
                                ("Print…", QKeySequence.Print, self.print_sheet), (None, None, None),
                                ("Close", QKeySequence.Close, self.close)):
            if text is None:
                m.addSeparator()
                continue
            a = m.addAction(text, slot)
            if key is not None:
                a.setShortcut(key)
                self.addAction(a)
        fb.setMenu(m)
        self.tabs.setCornerWidget(fb, Qt.TopLeftCorner)
        self.tabs.addTab(self._home(), "HOME")
        self.tabs.addTab(self._insert(), "INSERT")
        self.tabs.addTab(self._formulas(), "FORMULAS")
        self.tabs.addTab(self._data(), "DATA")
        self.tabs.addTab(self._view(), "VIEW")
        return self.tabs

    def _home(self) -> QWidget:
        clip = Group("Clipboard")
        clip.grid.addWidget(big("Paste", icon("edit-paste"), self.paste), 0, 0, 3, 1)
        clip.grid.addWidget(small("✂", self.cut, "Cut (Ctrl+X)", ic=icon("edit-cut")), 0, 1)
        clip.grid.addWidget(small("⎘", self.copy, "Copy (Ctrl+C)", ic=icon("edit-copy")), 1, 1)
        font = Group("Font")
        self.size_box = QComboBox()
        self.size_box.setEditable(True)
        self.size_box.addItems([str(s) for s in (8, 9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 36)])
        self.size_box.setCurrentText("10")
        self.size_box.setFixedWidth(52)
        self.size_box.textActivated.connect(lambda t: self.style_sel(size=float(t) if t.replace(".", "").isdigit() else None))
        font.grid.addWidget(row(self.size_box,
                                small("B", lambda: self.toggle("bold"), "Bold (Ctrl+B)", style="font-weight:bold"),
                                small("I", lambda: self.toggle("italic"), "Italic (Ctrl+I)", style="font-style:italic"),
                                small("U", lambda: self.toggle("underline"), "Underline (Ctrl+U)", style="text-decoration:underline")), 0, 0)
        font.grid.addWidget(row(small("▦ Fill", lambda: self.pick_colour("bg"), "Fill colour", style="background:#fff2a8"),
                                small("A Colour", lambda: self.pick_colour("fg"), "Font colour", style="color:#c62828;font-weight:bold"),
                                small("⌫", lambda: self.style_sel(clear=True), "Clear formatting")), 1, 0)
        align = Group("Alignment")
        align.grid.addWidget(row(small("⫷", lambda: self.style_sel(align="left"), "Align left", ic=icon("format-justify-left")),
                                 small("☰", lambda: self.style_sel(align="center"), "Centre", ic=icon("format-justify-center")),
                                 small("⫸", lambda: self.style_sel(align="right"), "Align right", ic=icon("format-justify-right"))), 0, 0)
        num = Group("Number")
        self.fmt_box = QComboBox()
        for label, key in (("General", "general"), ("Number", "number"), ("Currency £", "currency"),
                           ("Percentage", "percent"), ("Date", "date")):
            self.fmt_box.addItem(label, key)
        self.fmt_box.activated.connect(lambda i: self.style_sel(fmt=self.fmt_box.itemData(i)))
        num.grid.addWidget(self.fmt_box, 0, 0, 1, 3)
        num.grid.addWidget(small("£", lambda: self.style_sel(fmt="currency"), "Currency"), 1, 0)
        num.grid.addWidget(small("%", lambda: self.style_sel(fmt="percent"), "Percentage"), 1, 1)
        num.grid.addWidget(small(".0+", lambda: self.decimals(1), "More decimals"), 1, 2)
        num.grid.addWidget(small(".0−", lambda: self.decimals(-1), "Fewer decimals"), 1, 3)
        cells = Group("Cells")
        cells.grid.addWidget(small("+ Row", lambda: self.structure("insert_rows"), "Insert row above"), 0, 0)
        cells.grid.addWidget(small("+ Column", lambda: self.structure("insert_cols"), "Insert column left"), 1, 0)
        cells.grid.addWidget(small("− Row", lambda: self.structure("delete_rows"), "Delete row"), 0, 1)
        cells.grid.addWidget(small("− Column", lambda: self.structure("delete_cols"), "Delete column"), 1, 1)
        edit = Group("Editing")
        edit.grid.addWidget(small("Σ AutoSum", lambda: self.auto("SUM"), "AutoSum (Alt+=)"), 0, 0)
        edit.grid.addWidget(small("⬇ Fill Down", self.fill_down, "Fill Down (Ctrl+D)"), 1, 0)
        edit.grid.addWidget(small("A→Z Sort", lambda: self.sort(False), "Sort ascending"), 0, 1)
        edit.grid.addWidget(small("Z→A Sort", lambda: self.sort(True), "Sort descending"), 1, 1)
        edit.grid.addWidget(small("🔍 Find", self.find, "Find (Ctrl+F)"), 0, 2)
        edit.grid.addWidget(small("⌫ Clear", self.clear_contents, "Clear contents (Delete)"), 1, 2)
        return tab_page(clip, font, align, num, cells, edit)

    def _insert(self) -> QWidget:
        charts = Group("Charts")
        for i, (name, kind) in enumerate((("Column", "column"), ("Bar", "bar"), ("Line", "line"), ("Pie", "pie"))):
            charts.grid.addWidget(big(name, QIcon_safe(), lambda _=False, k=kind: self.chart(k),
                                      f"{name} chart from the selected cells"), 0, i)
        sheets = Group("Sheets")
        sheets.grid.addWidget(big("New\nSheet", QIcon_safe(), self.add_sheet), 0, 0)
        return tab_page(charts, sheets)

    def _formulas(self) -> QWidget:
        lib = Group("Function Library")
        lib.grid.addWidget(big("Insert\nFunction", QIcon_safe(), self.insert_function, "fx: choose a function"), 0, 0)
        for i, fn in enumerate(("SUM", "AVERAGE", "COUNT", "MAX", "MIN")):
            lib.grid.addWidget(small(fn.title(), lambda _=False, f=fn: self.auto(f), f"{fn} of the cells above"), i % 3, 1 + i // 3)
        return tab_page(lib)

    def _data(self) -> QWidget:
        srt = Group("Sort")
        srt.grid.addWidget(big("Sort\nA → Z", QIcon_safe(), lambda: self.sort(False)), 0, 0)
        srt.grid.addWidget(big("Sort\nZ → A", QIcon_safe(), lambda: self.sort(True)), 0, 1)
        ext = Group("Get Data")
        ext.grid.addWidget(big("From\nCSV", QIcon_safe(), self.import_csv), 0, 0)
        return tab_page(srt, ext)

    def _view(self) -> QWidget:
        show = Group("Show")
        grid = QCheckBox("Gridlines")
        grid.setChecked(True)
        grid.toggled.connect(self.table.setShowGrid)
        show.grid.addWidget(grid, 0, 0)
        frz = Group("Window")
        self.freeze_box = QCheckBox("Freeze top row")
        self.freeze_box.toggled.connect(self.freeze)
        frz.grid.addWidget(self.freeze_box, 0, 0)
        zoom = Group("Zoom")
        zoom.grid.addWidget(small("−", lambda: self.zoom(-1), "Zoom out"), 0, 0)
        zoom.grid.addWidget(small("100%", lambda: self.zoom(0), "Reset zoom"), 0, 1)
        zoom.grid.addWidget(small("+", lambda: self.zoom(1), "Zoom in"), 0, 2)
        return tab_page(show, frz, zoom)

    def _formula_bar(self) -> QWidget:
        w = QFrame()
        w.setObjectName("fbar")
        h = QHBoxLayout(w)
        h.setContentsMargins(4, 3, 4, 3)
        self.name_box = QLineEdit()
        self.name_box.setFixedWidth(80)
        self.name_box.setToolTip("Name box: type a cell like C12 and press Enter")
        self.name_box.returnPressed.connect(self.goto)
        fx = QLabel(" fx ")
        fx.setStyleSheet("font-style:italic; color:#555;")
        self.fx = QLineEdit()
        self.fx.setPlaceholderText("Type a value or a formula such as =SUM(A1:A10)")
        self.fx.returnPressed.connect(self.commit_fx)
        h.addWidget(self.name_box)
        h.addWidget(fx)
        h.addWidget(self.fx, 1)
        return w

    def _sheet_tabs(self) -> QWidget:
        w = QFrame()
        h = QHBoxLayout(w)
        h.setContentsMargins(4, 0, 4, 0)
        self.sheet_bar = QTabBar()
        self.sheet_bar.setShape(QTabBar.RoundedSouth)
        self.sheet_bar.setDrawBase(False)
        self.sheet_bar.currentChanged.connect(self.switch_sheet)
        self.sheet_bar.tabBarDoubleClicked.connect(self.rename_sheet)
        plus = small("+", self.add_sheet, "New sheet")
        h.addWidget(self.sheet_bar)
        h.addWidget(plus)
        h.addStretch()
        return w

    def _status(self) -> None:
        sb = QStatusBar()
        sb.setObjectName("status")
        self.stats_lab = QLabel()
        sb.addPermanentWidget(self.stats_lab)
        self.setStatusBar(sb)

    def _shortcuts(self) -> None:
        for key, fn in (("Ctrl+Z", self.undo.undo), ("Ctrl+Y", self.undo.redo), ("Ctrl+C", self.copy),
                        ("Ctrl+X", self.cut), ("Ctrl+V", self.paste), ("Ctrl+D", self.fill_down),
                        ("Ctrl+B", lambda: self.toggle("bold")), ("Ctrl+I", lambda: self.toggle("italic")),
                        ("Ctrl+U", lambda: self.toggle("underline")), ("Alt+=", lambda: self.auto("SUM")),
                        ("Ctrl+F", self.find), ("F2", lambda: self.table.edit(self.table.currentIndex()))):
            a = QAction(self)
            a.setShortcut(QKeySequence(key))
            a.setShortcutContext(Qt.WindowShortcut)
            a.triggered.connect(fn)
            self.addAction(a)

    def _style(self) -> None:
        self.setStyleSheet(f"""
            #titlebar {{ background: {ACCENT}; color: white; }}
            #titlebar QLabel, #titlebar QToolButton {{ color: white; }}
            #titlebar #logo {{ background: white; color: {ACCENT}; font-weight: bold; border-radius: 3px; }}
            QTabWidget#ribbon::pane {{ border-top: 1px solid #d4d4d4; }}
            QTabWidget#ribbon QTabBar::tab {{ padding: 5px 14px; background: transparent; color: #444; border: none; }}
            QTabWidget#ribbon QTabBar::tab:selected {{ color: {ACCENT}; background: white; border: 1px solid #d4d4d4; border-bottom: none; }}
            #filebtn {{ background: {ACCENT}; color: white; border: none; padding: 5px 16px; font-weight: bold; }}
            #filebtn::menu-indicator {{ image: none; }}
            #grouplabel {{ color: #666; font-size: 11px; }}
            #sep {{ color: #e0e0e0; }}
            #fbar {{ border-bottom: 1px solid #d4d4d4; background: white; }}
            QToolButton:hover {{ background: #e6f2e6; }}
            QTableView {{ gridline-color: #e1e1e1; selection-background-color: #cfe8cf; selection-color: black; }}
            QTableView QLineEdit {{ border: 2px solid {ACCENT}; }}
            QHeaderView::section {{ background: #f3f3f3; color: #444; border: none; border-right: 1px solid #dadada;
                                    border-bottom: 1px solid #dadada; padding: 2px; }}
            #status {{ background: {ACCENT}; color: white; }}
            #status QLabel {{ color: white; padding: 0 10px; }}
            QTabBar::tab:selected {{ color: {ACCENT}; font-weight: bold; }}
        """)

    # ---- state -----------------------------------------------------------
    def refresh(self) -> None:
        self.model.beginResetModel()
        self.wb.changed()
        self.model.endResetModel()
        sh = self.wb.sheets[self.si]
        hh = self.table.horizontalHeader()
        hh.blockSignals(True)
        for c in range(self.model.columnCount()):
            hh.resizeSection(c, sh.col_widths.get(c, 88))
        hh.blockSignals(False)
        self.sheet_bar.blockSignals(True)
        while self.sheet_bar.count():
            self.sheet_bar.removeTab(0)
        for s in self.wb.sheets:
            self.sheet_bar.addTab(s.name)
        self.sheet_bar.setCurrentIndex(self.si)
        self.sheet_bar.blockSignals(False)
        self.freeze_box.blockSignals(True)
        self.freeze_box.setChecked(sh.freeze_rows > 0)
        self.freeze_box.blockSignals(False)
        self._sync()
        self._title()

    def _sync(self) -> None:
        idx = self.table.currentIndex()
        if not idx.isValid():
            return
        self.name_box.setText(F.addr(idx.row(), idx.column()))
        self.fx.setText(self.wb.raw(self.si, idx.row(), idx.column()))
        fmt = self.wb.style(self.si, idx.row(), idx.column()).get("fmt", "general")
        self.fmt_box.setCurrentIndex(max(0, self.fmt_box.findData(fmt)))
        self._stats()

    def _stats(self) -> None:
        vals = [self.wb.value(self.si, i.row(), i.column()) for i in self.table.selectedIndexes()[:100000]]
        nums = [v for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool)]
        filled = [v for v in vals if v not in (None, "")]
        if len(vals) > 1 and nums:
            self.stats_lab.setText(f"AVERAGE: {F.fmt_general(round(sum(nums) / len(nums), 6))}    "
                                   f"COUNT: {len(filled)}    SUM: {F.fmt_general(round(sum(nums), 6))}")
        elif len(vals) > 1:
            self.stats_lab.setText(f"COUNT: {len(filled)}")
        else:
            self.stats_lab.setText("READY")

    def selection_rect(self) -> tuple[int, int, int, int]:
        idxs = self.table.selectedIndexes() or [self.table.currentIndex()]
        rows = [i.row() for i in idxs]
        cols = [i.column() for i in idxs]
        return min(rows), min(cols), max(rows), max(cols)

    def selected_cells(self):
        return [(i.row(), i.column()) for i in self.table.selectedIndexes()] or \
            [(self.table.currentIndex().row(), self.table.currentIndex().column())]

    # ---- editing ---------------------------------------------------------
    def _snap(self):
        return copy.deepcopy(self.wb.sheets[self.si])

    def _push(self, label: str, before) -> None:
        self.undo.push(Snapshot(self, self.si, label, before))
        self.wb.changed()
        self.model.dataChanged.emit(self.model.index(0, 0),
                                    self.model.index(self.model.rowCount() - 1, self.model.columnCount() - 1))
        self._sync()
        self._title()

    def set_cells(self, items, label: str = "Edit") -> None:
        before = self._snap()
        for r, c, raw in items:
            self.wb.set_raw(self.si, r, c, raw)
        self._push(label, before)

    def commit_fx(self) -> None:
        idx = self.table.currentIndex()
        self.set_cells([(idx.row(), idx.column(), self.fx.text())])
        self.move(1, 0)
        self.table.setFocus()

    def move(self, dr: int, dc: int) -> None:
        idx = self.table.currentIndex()
        r = max(0, idx.row() + dr)
        c = max(0, idx.column() + dc)
        self.table.setCurrentIndex(self.model.index(r, c))

    def goto(self) -> None:
        try:
            r, c = F.parse_addr(self.name_box.text().strip())
        except F.FormulaError:
            return
        self.table.setCurrentIndex(self.model.index(r, c))
        self.table.setFocus()

    def clear_contents(self) -> None:
        self.set_cells([(r, c, "") for r, c in self.selected_cells()], "Clear")

    def style_sel(self, clear: bool = False, **kw) -> None:
        before = self._snap()
        for r, c in self.selected_cells():
            if clear:
                cell = self.wb.sheets[self.si].cells.get((r, c))
                if cell:
                    cell.style = {}
            else:
                self.wb.set_style(self.si, r, c, **kw)
        self._push("Format", before)

    def toggle(self, key: str) -> None:
        r, c = self.selected_cells()[0]
        on = not self.wb.style(self.si, r, c).get(key)
        self.style_sel(**{key: True if on else None})

    def pick_colour(self, key: str) -> None:
        col = QColorDialog.getColor(QColor("#fff2a8" if key == "bg" else "#c62828"), self)
        if col.isValid():
            self.style_sel(**{key: col.name()})

    def decimals(self, d: int) -> None:
        r, c = self.selected_cells()[0]
        st = self.wb.style(self.si, r, c)
        cur = int(st.get("decimals", 2))
        fmt = st.get("fmt", "general")
        self.style_sel(decimals=max(0, min(10, cur + d)), fmt="number" if fmt == "general" else fmt)

    def structure(self, op: str) -> None:
        r1, c1, r2, c2 = self.selection_rect()
        before = self._snap()
        if op in ("insert_rows", "delete_rows"):
            getattr(self.wb, op)(self.si, r1, r2 - r1 + 1)
        else:
            getattr(self.wb, op)(self.si, c1, c2 - c1 + 1)
        self.model.beginResetModel()
        self.model.endResetModel()
        self._push(op.replace("_", " ").capitalize(), before)

    # ---- clipboard -------------------------------------------------------
    def copy(self, cut: bool = False) -> None:
        r1, c1, r2, c2 = self.selection_rect()
        grid = [[self.wb.raw(self.si, r, c) for c in range(c1, c2 + 1)] for r in range(r1, r2 + 1)]
        text = "\n".join("\t".join(self.wb.display(self.si, r, c) for c in range(c1, c2 + 1)) for r in range(r1, r2 + 1))
        self.clip = (r1, c1, grid, cut, text)
        QApplication.clipboard().setText(text)
        if cut:
            self.set_cells([(r, c, "") for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)], "Cut")

    def cut(self) -> None:
        self.copy(cut=True)

    def paste(self) -> None:
        idx = self.table.currentIndex()
        r0, c0 = idx.row(), idx.column()
        text = QApplication.clipboard().text()
        items = []
        if self.clip is not None and text == self.clip[4]:       # our own copy: keep formulas
            sr, sc, grid, was_cut, _t = self.clip
            for i, row_ in enumerate(grid):
                for j, raw in enumerate(row_):
                    moved = raw if was_cut else F.shift_formula(raw, r0 - sr, c0 - sc)
                    items.append((r0 + i, c0 + j, moved))
        else:
            for i, line in enumerate(text.rstrip("\n").split("\n")):
                for j, cell in enumerate(line.split("\t")):
                    items.append((r0 + i, c0 + j, cell))
        if items:
            self.set_cells(items, "Paste")

    # ---- formulas --------------------------------------------------------
    def auto(self, fn: str) -> None:
        """AutoSum: function of the numbers above (or to the left) of the cell."""
        r1, c1, r2, c2 = self.selection_rect()
        if (r1, c1) != (r2, c2):              # a selection: put results under each column
            items = [(r2 + 1, c, f"={fn}({F.addr(r1, c)}:{F.addr(r2, c)})") for c in range(c1, c2 + 1)]
            self.set_cells(items, "AutoSum")
            return
        r, c = r1, c1
        top = r - 1
        while top >= 0 and isinstance(self.wb.value(self.si, top, c), (int, float)) and self.wb.raw(self.si, top, c):
            top -= 1
        if top < r - 1:
            self.set_cells([(r, c, f"={fn}({F.addr(top + 1, c)}:{F.addr(r - 1, c)})")], "AutoSum")
            return
        left = c - 1
        while left >= 0 and isinstance(self.wb.value(self.si, r, left), (int, float)) and self.wb.raw(self.si, r, left):
            left -= 1
        if left < c - 1:
            self.set_cells([(r, c, f"={fn}({F.addr(r, left + 1)}:{F.addr(r, c - 1)})")], "AutoSum")
        else:
            self.fx.setText(f"={fn}()")
            self.fx.setFocus()
            self.fx.setCursorPosition(len(fn) + 2)

    def fill_down(self) -> None:
        r1, c1, r2, c2 = self.selection_rect()
        if r2 == r1:
            return
        items = [(r, c, F.shift_formula(self.wb.raw(self.si, r1, c), r - r1, 0))
                 for c in range(c1, c2 + 1) for r in range(r1 + 1, r2 + 1)]
        self.set_cells(items, "Fill Down")

    def insert_function(self) -> None:
        d = QDialog(self)
        d.setWindowTitle("Insert Function")
        v = QVBoxLayout(d)
        lst = QListWidget()
        for name in sorted(F.FUNCTION_HELP):
            lst.addItem(name)
        help_lab = QLabel()
        help_lab.setWordWrap(True)
        lst.currentTextChanged.connect(lambda n: help_lab.setText(F.FUNCTION_HELP.get(n, "")))
        lst.setCurrentRow(0)
        v.addWidget(lst)
        v.addWidget(help_lab)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        lst.itemDoubleClicked.connect(lambda _i: d.accept())
        v.addWidget(bb)
        if d.exec() == QDialog.Accepted and lst.currentItem():
            name = lst.currentItem().text()
            self.fx.setText(f"={name}()")
            self.fx.setFocus()
            self.fx.setCursorPosition(len(name) + 2)

    # ---- data ------------------------------------------------------------
    def sort(self, descending: bool) -> None:
        r1, c1, r2, c2 = self.selection_rect()
        if r1 == r2:
            sh = self.wb.sheets[self.si]
            rows, cols = sh.extent()
            r1, c1, r2, c2 = 0, 0, max(0, rows - 1), max(0, cols - 1)
            key = self.table.currentIndex().column()
        else:
            key = self.table.currentIndex().column()
            if not c1 <= key <= c2:
                key = c1
        # keep a bold header row in place
        if self.wb.style(self.si, r1, key).get("bold") and r2 > r1:
            r1 += 1
        before = self._snap()
        self.wb.sort_rows(self.si, r1, r2, c1, c2, key, descending)
        self._push("Sort", before)

    def find(self) -> None:
        text, ok = QInputDialog.getText(self, "Find", "Find what:")
        if not ok or not text:
            return
        sh = self.wb.sheets[self.si]
        cur = self.table.currentIndex()
        keys = sorted(sh.cells)
        start = (cur.row(), cur.column())
        for r, c in [k for k in keys if k > start] + [k for k in keys if k <= start]:
            if text.lower() in self.wb.display(self.si, r, c).lower() or text.lower() in sh.cells[(r, c)].raw.lower():
                self.table.setCurrentIndex(self.model.index(r, c))
                return
        self.statusBar().showMessage(f"'{text}' was not found", 4000)

    def import_csv(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import CSV", str(Path.home() / "Documents"), "CSV (*.csv *.tsv *.txt)")
        if not path:
            return
        other = Workbook.load_csv(Path(path))
        s = other.sheets[0]
        names = {x.name for x in self.wb.sheets}
        while s.name in names:
            s.name += " (2)"
        self.wb.sheets.append(s)
        self.si = len(self.wb.sheets) - 1
        self.refresh()

    def freeze(self, on: bool) -> None:
        self.wb.sheets[self.si].freeze_rows = 1 if on else 0
        # QTableView has no frozen panes: keep the header row visible by scrolling to it.
        self.statusBar().showMessage("Top row frozen: it will stay on screen when saved to Excel" if on else "", 4000)

    def zoom(self, d: int) -> None:
        f = self.table.font()
        size = 10 if d == 0 else max(6, min(24, f.pointSizeF() + d))
        f.setPointSizeF(size)
        self.table.setFont(f)
        self.table.verticalHeader().setDefaultSectionSize(int(size * 2.2))

    def _col_resized(self, idx: int, _old: int, new: int) -> None:
        self.wb.sheets[self.si].col_widths[idx] = new

    # ---- sheets ----------------------------------------------------------
    def switch_sheet(self, i: int) -> None:
        if 0 <= i < len(self.wb.sheets):
            self.si = i
            self.refresh()

    def add_sheet(self) -> None:
        self.wb.add_sheet()
        self.si = len(self.wb.sheets) - 1
        self.refresh()

    def rename_sheet(self, i: int) -> None:
        if i < 0:
            return
        name, ok = QInputDialog.getText(self, "Rename Sheet", "Sheet name:", text=self.wb.sheets[i].name)
        name = name.strip()
        if ok and name and "!" not in name and all(s.name != name for s in self.wb.sheets):
            old = self.wb.sheets[i].name
            self.wb.sheets[i].name = name
            for s in self.wb.sheets:                 # keep references working
                for cell in s.cells.values():
                    if cell.raw.startswith("=") and old in cell.raw:
                        cell.raw = cell.raw.replace(f"'{old}'!", f"'{name}'!").replace(f"{old}!", f"'{name}'!")
            self.refresh()

    # ---- charts ----------------------------------------------------------
    def chart(self, kind: str) -> None:
        r1, c1, r2, c2 = self.selection_rect()
        if r1 == r2 and c1 == c2:
            QMessageBox.information(self, APP, "Select the data first: labels in the first column, numbers next to them, "
                                               "and optionally a header row.")
            return
        val = lambda r, c: self.wb.value(self.si, r, c)
        has_header = any(isinstance(val(r1, c), str) for c in range(c1 + 1, c2 + 1))
        first = r1 + 1 if has_header else r1
        has_labels = any(isinstance(val(r, c1), str) for r in range(first, r2 + 1)) or c2 > c1
        data_c1 = c1 + 1 if has_labels and c2 > c1 else c1
        labels = [self.wb.display(self.si, r, c1) if has_labels and c2 > c1 else str(r - first + 1)
                  for r in range(first, r2 + 1)]
        series = []
        for c in range(data_c1, c2 + 1):
            name = self.wb.display(self.si, r1, c) if has_header else F.num_to_col(c)
            nums = [float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0
                    for v in (val(r, c) for r in range(first, r2 + 1))]
            series.append((name, nums))
        ch = QChart()
        ch.setAnimationOptions(QChart.NoAnimation)
        ch.setTitle(self.wb.display(self.si, r1, c1) if has_header and self.wb.display(self.si, r1, c1) else "Chart")
        palette = ["#2e7d32", "#c0603a", "#2f5496", "#f9a825", "#7b1fa2", "#00838f"]
        if kind == "pie":
            ps = QPieSeries()
            for lab, v in zip(labels, series[0][1]):
                sl = ps.append(f"{lab} ({F.fmt_general(v)})", v)
                sl.setLabelVisible(True)
            for i, sl in enumerate(ps.slices()):
                sl.setBrush(QColor(palette[i % len(palette)]))
            ch.addSeries(ps)
        elif kind == "line":
            ax = QBarCategoryAxis()
            ax.append(labels)
            ay = QValueAxis()
            ch.addAxis(ax, Qt.AlignBottom)
            ch.addAxis(ay, Qt.AlignLeft)
            lo, hi = 0.0, 0.0
            for i, (name, nums) in enumerate(series):
                ls = QLineSeries()
                ls.setName(name)
                for x, y in enumerate(nums):
                    ls.append(x, y)
                ls.setColor(QColor(palette[i % len(palette)]))
                ch.addSeries(ls)
                ls.attachAxis(ax)
                ls.attachAxis(ay)
                lo, hi = min([lo] + nums), max([hi] + nums)
        else:
            bs = QBarSeries() if kind == "column" else QHorizontalBarSeries()
            for i, (name, nums) in enumerate(series):
                s = QBarSet(name)
                s.append(nums)
                s.setColor(QColor(palette[i % len(palette)]))
                bs.append(s)
            ch.addSeries(bs)
            ax = QBarCategoryAxis()
            ax.append(labels)
            ay = QValueAxis()
            if kind == "column":
                ch.addAxis(ax, Qt.AlignBottom)
                ch.addAxis(ay, Qt.AlignLeft)
            else:
                ch.addAxis(ax, Qt.AlignLeft)
                ch.addAxis(ay, Qt.AlignBottom)
            bs.attachAxis(ax)
            bs.attachAxis(ay)
        if kind != "pie":
            ay.setMin(min(0.0, min((min(n) for _, n in series), default=0.0)))
            ay.setMax(max((max(n) for _, n in series), default=1.0) * 1.1 or 1.0)
            ay.applyNiceNumbers()
            ay.setLabelFormat("%.0f")
        if not (has_header and self.wb.display(self.si, r1, c1)) or kind != "pie":
            ch.setTitle(" and ".join(n for n, _ in series))
        ch.legend().setVisible(len(series) > 1 or kind == "pie")
        ch.legend().setAlignment(Qt.AlignBottom)
        d = QDialog(self)
        d.setWindowTitle(f"{kind.capitalize()} chart")
        v = QVBoxLayout(d)
        view = QChartView(ch)
        view.setRenderHint(QPainter.Antialiasing)
        v.addWidget(view)
        save = QPushButton("Save as picture…")
        save.clicked.connect(lambda: self._save_chart(view))
        v.addWidget(save)
        d.resize(640, 440)
        self._last_chart = (d, view)
        d.show()

    def _save_chart(self, view) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save chart", str(Path.home() / "Pictures" / "chart.png"), "PNG (*.png)")
        if path:
            view.grab().save(path)

    # ---- files -----------------------------------------------------------
    def new(self) -> None:
        w = Sheets()
        w.show()
        _windows.append(w)

    def open(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open", str(Path.home() / "Documents"), OPEN_FILTERS)
        if not path:
            return
        if self.path is None and self.undo.isClean() and not any(s.cells for s in self.wb.sheets):
            self.open_path(Path(path))
            self.refresh()
        else:
            w = Sheets(path)
            w.show()
            _windows.append(w)

    def open_path(self, p: Path) -> None:
        try:
            if p.suffix.lower() in (".ods", ".xls"):
                with tempfile.TemporaryDirectory() as td:
                    soffice = shutil.which("soffice") or shutil.which("libreoffice")
                    if not soffice:
                        raise SheetFileError("Opening .ods/.xls files needs LibreOffice.")
                    subprocess.run([soffice, "--headless", "--convert-to", "xlsx", "--outdir", td, str(p)],
                                   check=True, capture_output=True, timeout=120)
                    self.wb = Workbook.load(Path(td) / (p.stem + ".xlsx"))
            else:
                self.wb = Workbook.load(p)
        except (SheetFileError, OSError, F.FormulaError, subprocess.SubprocessError) as exc:
            QMessageBox.warning(self, APP, f"Could not open {p.name}:\n{exc}")
            return
        self.si = 0
        self.path = p if p.suffix.lower() == ".mysheet" else None
        if self.path is None:
            self.untitled = p.stem
        self.undo.clear()

    def save(self) -> bool:
        if self.path is None:
            return self.save_as()
        return self.write(self.path)

    def save_as(self) -> bool:
        start = str(self.path or Path.home() / "Documents" / (self.untitled + ".mysheet"))
        path, flt = QFileDialog.getSaveFileName(self, "Save As", start, FILTERS)
        if not path:
            return False
        p = Path(path)
        if not p.suffix:
            p = p.with_suffix(".xlsx" if flt.startswith("Excel") else ".csv" if flt.startswith("CSV") else ".mysheet")
        return self.write(p)

    def write(self, p: Path) -> bool:
        try:
            if p.suffix.lower() == ".csv":
                self.wb.save_csv(p, self.si)
            else:
                self.wb.save(p)
        except (OSError, SheetFileError) as exc:
            QMessageBox.warning(self, APP, f"Could not save {p.name}:\n{exc}")
            return False
        if p.suffix.lower() == ".mysheet":
            self.path = p
            self.undo.setClean()
        self.statusBar().showMessage(f"Saved {p}", 4000)
        self._title()
        return True

    def to_html(self) -> str:
        rows, cols = self.wb.sheets[self.si].extent()
        out = ["<table border='1' cellspacing='0' cellpadding='3' style='border-collapse:collapse;font-size:9pt'>"]
        for r in range(rows):
            out.append("<tr>")
            for c in range(cols):
                st = self.wb.style(self.si, r, c)
                css = []
                if st.get("bold"):
                    css.append("font-weight:bold")
                if st.get("bg"):
                    css.append(f"background:{st['bg']}")
                if st.get("fg"):
                    css.append(f"color:{st['fg']}")
                v = self.wb.value(self.si, r, c)
                align = "right" if isinstance(v, (int, float)) and not isinstance(v, bool) else "left"
                out.append(f"<td align='{st.get('align', align)}' style='{';'.join(css)}'>"
                           f"{html.escape(self.wb.display(self.si, r, c))}</td>")
            out.append("</tr>")
        out.append("</table>")
        return "".join(out)

    def _print_to(self, printer: QPrinter) -> None:
        doc = QTextDocument()
        doc.setHtml(f"<h3>{html.escape(self.wb.sheets[self.si].name)}</h3>" + self.to_html())
        doc.print_(printer)

    def export_pdf(self) -> None:
        start = str(Path.home() / "Documents" / ((self.path.stem if self.path else self.untitled) + ".pdf"))
        path, _ = QFileDialog.getSaveFileName(self, "Export as PDF", start, "PDF (*.pdf)")
        if path:
            printer = QPrinter(QPrinter.HighResolution)
            printer.setOutputFormat(QPrinter.PdfFormat)
            printer.setOutputFileName(path)
            printer.setPageOrientation(QPageLayout.Landscape)
            self._print_to(printer)

    def print_sheet(self) -> None:
        printer = QPrinter(QPrinter.HighResolution)
        printer.setPageOrientation(QPageLayout.Landscape)
        if QPrintDialog(printer, self).exec() == QDialog.Accepted:
            self._print_to(printer)

    def closeEvent(self, e) -> None:
        if not self.undo.isClean():
            r = QMessageBox.question(self, APP, f"Save changes to {self.path.name if self.path else self.untitled}?",
                                     QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if r == QMessageBox.Cancel or (r == QMessageBox.Save and not self.save()):
                e.ignore()
                return
        e.accept()


def QIcon_safe():
    from PySide6.QtGui import QIcon
    return QIcon()


_windows: list[Sheets] = []


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QApplication.instance() or QApplication(argv)
    _look.apply(app, ACCENT)
    app.setApplicationName(APP)
    app.setOrganizationName("Future OS")
    app.setDesktopFileName("future-sheets")
    files = [a for a in argv[1:] if not a.startswith("-")]
    for f in files or [None]:
        w = Sheets(f)
        w.show()
        _windows.append(w)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
