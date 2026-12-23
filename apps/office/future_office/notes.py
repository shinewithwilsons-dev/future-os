"""Future Notes: a notebook with coloured sections, pages, to-do boxes, tags, pictures and search."""
from __future__ import annotations

import sys
import time
from pathlib import Path

from . import look as _look
from PySide6.QtCore import QSettings, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import (QAction, QBrush, QColor, QFont, QIcon, QImage, QKeySequence, QPageSize, QPainter,
                           QPixmap, QTextCharFormat, QTextCursor, QTextDocument, QTextListFormat,
                           QTextTableFormat)
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import (QApplication, QColorDialog, QComboBox, QFileDialog, QFrame, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
                               QMenu, QMessageBox, QSplitter, QTextEdit, QToolBar, QToolButton,
                               QVBoxLayout, QWidget)

from . import notebook as nbmod
from .notebook import TAGS, Notebook, NotebookError, Page

ACCENT = "#c2185b"
BOX, TICK = "\u2610", "\u2611"
TAG_MARK = {"todo": "\u2610", "important": "\u2605", "question": "?", "idea": "\u2728"}


def default_path() -> Path:
    return Path.home() / "Documents" / "Notebook.mynotes"


def tint(colour: str, amount: float = 0.16) -> str:
    c = QColor(colour)
    mix = lambda v: round(255 + (v - 255) * amount)  # noqa: E731
    return QColor(mix(c.red()), mix(c.green()), mix(c.blue())).name()


def swatch(colour: str, size: int = 12) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(colour))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(0, 0, size, size, 3, 3)
    p.end()
    return QIcon(pm)


class PageEdit(QTextEdit):
    """Rich-text page; pictures come from the notebook, and clicking a to-do box ticks it."""

    def __init__(self, owner: "Notes") -> None:
        super().__init__()
        self.owner = owner
        self.setAcceptRichText(True)
        self.document().setDocumentMargin(18)

    def loadResource(self, kind, url):
        name = url.toString()
        if name.startswith("media/"):
            data = self.owner.nb.media.get(name[6:])
            if data is not None:
                img = QImage()
                img.loadFromData(data)
                return img
        return super().loadResource(kind, url)

    def mouseReleaseEvent(self, e) -> None:
        super().mouseReleaseEvent(e)
        if e.button() == Qt.LeftButton and not self.textCursor().hasSelection():
            c = self.cursorForPosition(e.position().toPoint())
            for move in (QTextCursor.NextCharacter, QTextCursor.PreviousCharacter):
                t = QTextCursor(c)
                if move == QTextCursor.PreviousCharacter:
                    t.movePosition(QTextCursor.PreviousCharacter)
                t.movePosition(QTextCursor.NextCharacter, QTextCursor.KeepAnchor)
                if t.selectedText() in (BOX, TICK):
                    self.owner.toggle_box(t)
                    return

    def insertFromMimeData(self, src) -> None:
        if src.hasImage():
            img = QImage(src.imageData())
            self.owner.insert_image_obj(img, "pasted.png")
            return
        super().insertFromMimeData(src)


class Notes(QMainWindow):
    def __init__(self, path: str | Path | None = None) -> None:
        super().__init__()
        self.settings = QSettings("Future OS", "Future Notes")
        self.path = Path(path or self.settings.value("last", "") or default_path())
        self.page: Page | None = None
        self.loading = False
        self.dirty = False
        self.dirty_body = False
        self.saver = QTimer(self, singleShot=True, interval=1200)
        self.saver.timeout.connect(self.save)
        self.build_ui()
        self.open_path(self.path, create=True)
        self.resize(1180, 720)

    # ----- UI -----
    def build_ui(self) -> None:
        self.setStyleSheet(f"""
            QMainWindow, #root {{ background:#fbf6f8; }}
            QListWidget {{ background:white; border:none; font-size:13px; outline:0; }}
            QListWidget::item {{ padding:7px 8px; border-radius:6px; margin:1px 4px; }}
            QListWidget::item:selected {{ background:#fbe3ec; color:#6a0f33; }}
            #side {{ background:#f5e9ee; }}
            #side QListWidget {{ background:transparent; }}
            #side QListWidget::item:selected {{ background:white; color:#6a0f33; font-weight:600; }}
            #head {{ background:{ACCENT}; }}
            #head QLabel {{ color:white; }}
            #title {{ font-size:24px; font-weight:600; border:none; background:transparent; color:#222; }}
            #stamp {{ color:#888; }}
            QToolBar {{ background:white; border:none; border-bottom:1px solid #efdbe3; spacing:2px; padding:3px; }}
            QToolButton {{ padding:4px 6px; border-radius:4px; }}
            QToolButton:hover {{ background:#fbe3ec; }}
            QToolButton:checked {{ background:#f6c9d9; }}
            #addbtn {{ color:{ACCENT}; font-weight:bold; text-align:left; padding:8px; }}
        """)
        root = QWidget(objectName="root")
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        head = QFrame(objectName="head")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(16, 8, 16, 8)
        logo = QLabel("N")
        logo.setFixedSize(30, 30)
        logo.setAlignment(Qt.AlignCenter)
        logo.setStyleSheet(f"background:white; color:{ACCENT}; font-weight:bold; font-size:18px; border-radius:6px;")
        self.nb_label = QLabel()
        self.nb_label.setStyleSheet("font-size:17px; font-weight:600;")
        self.nb_label.setCursor(Qt.PointingHandCursor)
        self.nb_label.mousePressEvent = lambda e: self.notebook_menu()
        self.search = QLineEdit(placeholderText="Search all pages  (Ctrl+E)")
        self.search.setFixedWidth(300)
        self.search.setClearButtonEnabled(True)
        self.search.setStyleSheet("QLineEdit { background:white; border:none; border-radius:14px; padding:5px 12px; }")
        self.search.textChanged.connect(self.run_search)
        self.tag_filter = QComboBox()
        self.tag_filter.addItem("All pages", None)
        for k, name in TAGS.items():
            self.tag_filter.addItem(f"{TAG_MARK[k]}  {name}", k)
        self.tag_filter.currentIndexChanged.connect(lambda: self.run_search(self.search.text()))
        hl.addWidget(logo)
        hl.addWidget(self.nb_label)
        hl.addStretch()
        hl.addWidget(self.tag_filter)
        hl.addWidget(self.search)
        v.addWidget(head)

        split = QSplitter()
        split.setHandleWidth(1)
        # sections
        side = QFrame(objectName="side")
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 8, 0, 8)
        cap = QLabel("  SECTIONS")
        cap.setStyleSheet("color:#8a6a76; font-size:11px; font-weight:bold;")
        self.sections = QListWidget()
        self.sections.setIconSize(QSize(12, 12))
        self.sections.currentRowChanged.connect(self.show_section)
        self.sections.setContextMenuPolicy(Qt.CustomContextMenu)
        self.sections.customContextMenuRequested.connect(self.section_menu)
        self.sections.itemDoubleClicked.connect(lambda _: self.rename_section())
        add_s = QToolButton(objectName="addbtn", text="+  Add section")
        add_s.clicked.connect(self.add_section)
        sl.addWidget(cap)
        sl.addWidget(self.sections, 1)
        sl.addWidget(add_s)
        # pages
        pages = QFrame()
        pages.setStyleSheet("background:white;")
        pl = QVBoxLayout(pages)
        pl.setContentsMargins(0, 8, 0, 8)
        self.pages_cap = QLabel("  PAGES")
        self.pages_cap.setStyleSheet("color:#8a6a76; font-size:11px; font-weight:bold;")
        self.pages = QListWidget()
        self.pages.currentItemChanged.connect(lambda cur, _prev: self.show_page(cur))
        self.pages.setContextMenuPolicy(Qt.CustomContextMenu)
        self.pages.customContextMenuRequested.connect(self.page_menu)
        add_p = QToolButton(objectName="addbtn", text="+  Add page")
        add_p.clicked.connect(self.add_page)
        pl.addWidget(self.pages_cap)
        pl.addWidget(self.pages, 1)
        pl.addWidget(add_p)
        # editor
        ed = QWidget()
        ed.setStyleSheet("background:white;")
        el = QVBoxLayout(ed)
        el.setContentsMargins(0, 0, 0, 0)
        el.setSpacing(0)
        self.tb = QToolBar()
        self.tb.setIconSize(QSize(16, 16))
        el.addWidget(self.tb)
        top = QVBoxLayout()
        top.setContentsMargins(28, 14, 28, 0)
        self.title = QLineEdit(objectName="title", placeholderText="Page title")
        self.title.textEdited.connect(self.title_changed)
        self.stamp = QLabel(objectName="stamp")
        self.tag_row = QLabel()
        self.tag_row.setStyleSheet(f"color:{ACCENT};")
        top.addWidget(self.title)
        sr = QHBoxLayout()
        sr.addWidget(self.stamp)
        sr.addSpacing(16)
        sr.addWidget(self.tag_row)
        sr.addStretch()
        top.addLayout(sr)
        el.addLayout(top)
        self.edit = PageEdit(self)
        self.edit.setFrameShape(QFrame.NoFrame)
        self.edit.setStyleSheet("QTextEdit { background:white; padding-left:10px; font-size:14px; }")
        self.edit.textChanged.connect(self.body_changed)
        self.edit.currentCharFormatChanged.connect(self.sync_format)
        el.addWidget(self.edit, 1)
        self.empty = QLabel("Add a page to start writing.")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setStyleSheet("color:#999; font-size:15px;")
        el.addWidget(self.empty)
        split.addWidget(side)
        split.addWidget(pages)
        split.addWidget(ed)
        split.setSizes([210, 250, 720])
        split.setStretchFactor(2, 1)
        v.addWidget(split, 1)
        self.setCentralWidget(root)
        self.build_toolbar()
        self.build_shortcuts()

    def act(self, text: str, slot, key=None, checkable=False, tip=None) -> QAction:
        a = QAction(text, self)
        a.triggered.connect(slot)
        if key:
            a.setShortcut(QKeySequence(key))
        a.setCheckable(checkable)
        a.setToolTip(tip or text)
        self.tb.addAction(a)
        return a

    def build_toolbar(self) -> None:
        self.font_size = QComboBox()
        self.font_size.addItems(["10", "11", "12", "14", "16", "18", "24", "32"])
        self.font_size.setCurrentText("14")
        self.font_size.textActivated.connect(lambda s: self.merge(size=float(s)))
        self.tb.addWidget(self.font_size)
        self.a_bold = self.act("B", lambda: self.merge(bold=self.a_bold.isChecked()), "Ctrl+B", True, "Bold")
        self.a_italic = self.act("I", lambda: self.merge(italic=self.a_italic.isChecked()), "Ctrl+I", True, "Italic")
        self.a_under = self.act("U", lambda: self.merge(under=self.a_under.isChecked()), "Ctrl+U", True, "Underline")
        self.a_strike = self.act("S", lambda: self.merge(strike=self.a_strike.isChecked()), "Ctrl+-", True, "Strikethrough")
        f = self.a_bold.font(); f.setBold(True); self.a_bold.setFont(f)
        f = self.a_italic.font(); f.setItalic(True); self.a_italic.setFont(f)
        f = self.a_under.font(); f.setUnderline(True); self.a_under.setFont(f)
        f = self.a_strike.font(); f.setStrikeOut(True); self.a_strike.setFont(f)
        self.act("\u270e", lambda: self.merge(bg="#fff176"), "Ctrl+Alt+H", tip="Highlight in yellow")
        self.act("A", self.pick_colour, tip="Text colour")
        self.tb.addSeparator()
        self.act("H1", lambda: self.heading(1), "Ctrl+Alt+1", tip="Heading 1")
        self.act("H2", lambda: self.heading(2), "Ctrl+Alt+2", tip="Heading 2")
        self.act("\u2022 List", lambda: self.make_list(QTextListFormat.ListDisc), "Ctrl+.", tip="Bulleted list")
        self.act("1. List", lambda: self.make_list(QTextListFormat.ListDecimal), "Ctrl+/", tip="Numbered list")
        self.act(f"{BOX} To do", self.add_box, "Ctrl+1", tip="Add a to-do box (click it to tick)")
        self.tb.addSeparator()
        tag_btn = QToolButton(text="\u2605 Tag")
        tag_btn.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(tag_btn)
        self.tag_actions = {}
        for k, name in TAGS.items():
            a = menu.addAction(f"{TAG_MARK[k]}  {name}")
            a.setCheckable(True)
            a.triggered.connect(lambda on, key=k: self.set_tag(key, on))
            self.tag_actions[k] = a
        tag_btn.setMenu(menu)
        self.tb.addWidget(tag_btn)
        self.act("\U0001f5bc", self.insert_picture, tip="Insert a picture")
        self.act("\u25a6", self.insert_table, tip="Insert a table")
        self.act("\U0001f552", self.insert_date, "Alt+Shift+D", tip="Insert today's date and time")
        self.tb.addSeparator()
        self.act("Export\u2026", self.export_page, tip="Save this page as PDF, HTML or text")

    def build_shortcuts(self) -> None:
        for key, slot in (("Ctrl+E", lambda: (self.search.setFocus(), self.search.selectAll())),
                          ("Ctrl+N", self.add_page), ("Ctrl+T", self.add_section),
                          ("Ctrl+S", self.save), ("Ctrl+O", self.open_dialog)):
            a = QAction(self)
            a.setShortcut(QKeySequence(key))
            a.triggered.connect(slot)
            self.addAction(a)

    # ----- notebook -----
    def open_path(self, path: Path, create: bool = False) -> bool:
        self.flush()
        try:
            if path.exists():
                nb = Notebook.load(path)
            elif create:
                path.parent.mkdir(parents=True, exist_ok=True)
                nb = Notebook.starter()
                nb.save(path)
            else:
                raise NotebookError("File not found")
        except (NotebookError, OSError) as exc:
            QMessageBox.warning(self, "Future Notes", f"Could not open {path.name}:\n{exc}")
            return False
        self.nb, self.path = nb, path
        self.settings.setValue("last", str(path))
        self.page = None
        self.nb_label.setText(f"{nb.title}  \u25be")
        self.setWindowTitle(f"{nb.title} - Future Notes")
        self.fill_sections()
        return True

    def notebook_menu(self) -> None:
        m = QMenu(self)
        m.addAction("New notebook\u2026", self.new_notebook)
        m.addAction("Open notebook\u2026", self.open_dialog)
        m.addAction("Rename notebook\u2026", self.rename_notebook)
        recent = [p for p in (self.settings.value("recent", []) or []) if Path(p).exists() and Path(p) != self.path]
        if recent:
            m.addSeparator()
            for p in recent[:6]:
                m.addAction(Path(p).stem, lambda p=p: self.open_path(Path(p)))
        m.exec(self.nb_label.mapToGlobal(self.nb_label.rect().bottomLeft()))

    def remember(self) -> None:
        rec = [str(self.path)] + [p for p in (self.settings.value("recent", []) or []) if p != str(self.path)]
        self.settings.setValue("recent", rec[:8])

    def new_notebook(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "New notebook", str(Path.home() / "Documents" / "Notebook.mynotes"),
                                              "Future Notes (*.mynotes)")
        if path:
            path = Path(path if path.endswith(".mynotes") else path + ".mynotes")
            self.flush()
            Notebook.starter(path.stem).save(path)
            self.open_path(path)
            self.remember()

    def open_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open notebook", str(self.path.parent), "Future Notes (*.mynotes)")
        if path and self.open_path(Path(path)):
            self.remember()

    def rename_notebook(self) -> None:
        t, ok = QInputDialog.getText(self, "Rename notebook", "Name:", text=self.nb.title)
        if ok and t.strip():
            self.nb.title = t.strip()
            self.nb_label.setText(f"{self.nb.title}  \u25be")
            self.setWindowTitle(f"{self.nb.title} - Future Notes")
            self.touch()

    # ----- sections -----
    def fill_sections(self, select: int = 0) -> None:
        self.sections.blockSignals(True)
        self.sections.clear()
        for s in self.nb.sections:
            it = QListWidgetItem(swatch(s.colour), s.title)
            self.sections.addItem(it)
        self.sections.blockSignals(False)
        if self.nb.sections:
            self.sections.setCurrentRow(min(select, len(self.nb.sections) - 1))
        else:
            self.show_section(-1)

    def current_section(self):
        r = self.sections.currentRow()
        return self.nb.sections[r] if 0 <= r < len(self.nb.sections) else None

    def show_section(self, row: int, select_page: str | None = None) -> None:
        if self.search.text() or self.tag_filter.currentData():
            self.search.blockSignals(True); self.search.clear(); self.search.blockSignals(False)
            self.tag_filter.blockSignals(True); self.tag_filter.setCurrentIndex(0); self.tag_filter.blockSignals(False)
        s = self.current_section()
        self.pages_cap.setText(f"  {s.title.upper()}" if s else "  PAGES")
        if s:
            self.pages.setStyleSheet(f"QListWidget::item {{ padding:7px 8px; border-radius:6px; margin:1px 4px; }}"
                                     f"QListWidget::item:selected {{ background:{tint(s.colour)};"
                                     f" color:#222; border-left:3px solid {s.colour}; }}")
        self.pages.blockSignals(True)
        self.pages.clear()
        target = None
        for p in (s.pages if s else []):
            it = self.page_item(p)
            self.pages.addItem(it)
            if p.id == select_page:
                target = it
        self.pages.blockSignals(False)
        if target is None and self.pages.count():
            target = self.pages.item(0)
        if target:
            self.pages.setCurrentItem(target)
        else:
            self.show_page(None)

    def page_item(self, p: Page, snippet: str | None = None) -> QListWidgetItem:
        marks = "".join(TAG_MARK[t] for t in p.tags)
        done, total = p.todo_counts()
        sub = snippet if snippet is not None else (f"{done}/{total} done" if total else p.modified[:10])
        it = QListWidgetItem(f"{p.title or 'Untitled page'}  {marks}\n{sub}")
        it.setData(Qt.UserRole, p.id)
        return it

    def add_section(self) -> None:
        t, ok = QInputDialog.getText(self, "Add section", "Section name:", text="New section")
        if ok and t.strip():
            self.nb.add_section(t.strip())
            self.touch()
            self.fill_sections(len(self.nb.sections) - 1)
            self.add_page()

    def rename_section(self) -> None:
        s = self.current_section()
        if s:
            t, ok = QInputDialog.getText(self, "Rename section", "Section name:", text=s.title)
            if ok and t.strip():
                s.title = t.strip()
                self.sections.currentItem().setText(s.title)
                self.pages_cap.setText(f"  {s.title.upper()}")
                self.touch()

    def section_menu(self, pos) -> None:
        s = self.current_section()
        if not s:
            return
        m = QMenu(self)
        m.addAction("Rename\u2026", self.rename_section)
        col = m.addMenu("Colour")
        for c in nbmod.COLOURS:
            col.addAction(swatch(c, 14), c, lambda c=c: self.set_section_colour(c))
        m.addAction("Move up", lambda: self.move_section(-1))
        m.addAction("Move down", lambda: self.move_section(1))
        m.addSeparator()
        m.addAction("Delete section\u2026", self.delete_section)
        m.exec(self.sections.mapToGlobal(pos))

    def set_section_colour(self, c: str) -> None:
        s = self.current_section()
        s.colour = c
        self.sections.currentItem().setIcon(swatch(c))
        self.show_section(self.sections.currentRow(), self.page.id if self.page else None)
        self.touch()

    def move_section(self, d: int) -> None:
        r = self.sections.currentRow()
        j = r + d
        if 0 <= j < len(self.nb.sections):
            self.flush()
            secs = self.nb.sections
            secs[r], secs[j] = secs[j], secs[r]
            self.fill_sections(j)
            self.touch()

    def delete_section(self, confirm: bool = True) -> None:
        s = self.current_section()
        if not s:
            return
        if confirm and QMessageBox.question(self, "Delete section",
                                            f"Delete \u201c{s.title}\u201d and its {len(s.pages)} page(s)?") != QMessageBox.Yes:
            return
        self.page = None
        r = self.sections.currentRow()
        self.nb.sections.remove(s)
        self.touch()
        self.fill_sections(max(0, r - 1))

    # ----- pages -----
    def add_page(self) -> None:
        s = self.current_section()
        if not s:
            s = self.nb.add_section("Quick notes")
            self.fill_sections(0)
        self.flush()
        p = Page("", "")
        s.pages.append(p)
        self.touch()
        self.show_section(self.sections.currentRow(), p.id)
        self.title.setFocus()

    def show_page(self, item: QListWidgetItem | None) -> None:
        self.flush()
        found = self.nb.find_page(item.data(Qt.UserRole)) if item else None
        self.page = found[1] if found else None
        has = self.page is not None
        for w in (self.title, self.stamp, self.edit, self.tb, self.tag_row):
            w.setVisible(has)
        self.empty.setVisible(not has)
        if not has:
            return
        self.loading = True
        p = self.page
        self.title.setText(p.title)
        self.edit.setHtml(p.html)
        self.loading = False
        self.update_stamp()
        for k, a in self.tag_actions.items():
            a.setChecked(k in p.tags)
        self.update_tags()

    def update_stamp(self) -> None:
        if self.page:
            try:
                t = time.strptime(self.page.created, "%Y-%m-%dT%H:%M:%S")
                self.stamp.setText(time.strftime("%A %d %B %Y  %H:%M", t))
            except ValueError:
                self.stamp.setText(self.page.created)

    def update_tags(self) -> None:
        self.tag_row.setText("   ".join(f"{TAG_MARK[t]} {TAGS[t]}" for t in self.page.tags) if self.page else "")

    def page_menu(self, pos) -> None:
        item = self.pages.itemAt(pos)
        if not item:
            return
        m = QMenu(self)
        m.addAction("Delete page", self.delete_page)
        m.addAction("Duplicate page", self.duplicate_page)
        mv = m.addMenu("Move to section")
        for s in self.nb.sections:
            if s is not self.current_section():
                mv.addAction(swatch(s.colour), s.title, lambda s=s: self.move_page_to(s))
        m.addAction("Move up", lambda: self.move_page(-1))
        m.addAction("Move down", lambda: self.move_page(1))
        m.exec(self.pages.mapToGlobal(pos))

    def delete_page(self) -> None:
        if not self.page:
            return
        found = self.nb.find_page(self.page.id)
        s, p = found
        i = s.pages.index(p)
        s.pages.remove(p)
        self.page = None
        self.touch()
        nxt = s.pages[min(i, len(s.pages) - 1)].id if s.pages else None
        self.show_section(self.nb.sections.index(s), nxt)

    def duplicate_page(self) -> None:
        if self.page:
            self.flush()
            s, p = self.nb.find_page(self.page.id)
            q = Page(p.title + " (copy)", p.html, list(p.tags))
            s.pages.insert(s.pages.index(p) + 1, q)
            self.touch()
            self.show_section(self.nb.sections.index(s), q.id)

    def move_page_to(self, s) -> None:
        if self.page:
            self.flush()
            pid = self.page.id
            self.nb.move_page(pid, s)
            self.touch()
            self.sections.setCurrentRow(self.nb.sections.index(s))
            self.show_section(self.nb.sections.index(s), pid)

    def move_page(self, d: int) -> None:
        if self.page:
            self.flush()
            s, p = self.nb.find_page(self.page.id)
            i = s.pages.index(p)
            j = i + d
            if 0 <= j < len(s.pages):
                s.pages[i], s.pages[j] = s.pages[j], s.pages[i]
                self.touch()
                self.show_section(self.nb.sections.index(s), p.id)

    # ----- editing -----
    def title_changed(self, text: str) -> None:
        if self.page and not self.loading:
            self.page.title = text
            it = self.pages.currentItem()
            if it:
                it.setText(self.page_item(self.page).text())
            self.touch(page=True)

    def body_changed(self) -> None:
        if self.page and not self.loading:
            self.dirty_body = True
            self.touch(page=True)

    def touch(self, page: bool = False) -> None:
        if page and self.page:
            self.page.modified = time.strftime("%Y-%m-%dT%H:%M:%S")
        self.dirty = True
        self.saver.start()

    def flush(self) -> None:
        """Copy the editor into the page model (cheap; called before switching pages)."""
        if self.page is not None and self.dirty_body:
            self.page.html = self.edit.toHtml()
            self.dirty_body = False
            it = self.pages.currentItem()
            if it and it.data(Qt.UserRole) == self.page.id:
                it.setText(self.page_item(self.page).text())

    def save(self) -> bool:
        self.flush()
        if not self.dirty:
            return True
        try:
            self.nb.save(self.path)
        except OSError as exc:
            QMessageBox.warning(self, "Future Notes", f"Could not save {self.path}:\n{exc}")
            return False
        self.dirty = False
        self.statusBar().showMessage(f"Saved {time.strftime('%H:%M:%S')}", 3000)
        return True

    def merge(self, bold=None, italic=None, under=None, strike=None, size=None, bg=None, fg=None) -> None:
        f = QTextCharFormat()
        if bold is not None:
            f.setFontWeight(QFont.Bold if bold else QFont.Normal)
        if italic is not None:
            f.setFontItalic(italic)
        if under is not None:
            f.setFontUnderline(under)
        if strike is not None:
            f.setFontStrikeOut(strike)
        if size:
            f.setFontPointSize(size)
        if bg:
            cur = self.edit.textCursor().charFormat().background().color().name()
            f.setBackground(QColor("transparent") if cur == bg else QColor(bg))
        if fg:
            f.setForeground(QColor(fg))
        self.edit.mergeCurrentCharFormat(f)
        self.edit.setFocus()

    def pick_colour(self) -> None:
        c = QColorDialog.getColor(QColor("#c62828"), self, "Text colour")
        if c.isValid():
            self.merge(fg=c.name())

    def sync_format(self, f: QTextCharFormat) -> None:
        self.a_bold.setChecked(f.fontWeight() >= QFont.Bold)
        self.a_italic.setChecked(f.fontItalic())
        self.a_under.setChecked(f.fontUnderline())
        self.a_strike.setChecked(f.fontStrikeOut())
        if f.fontPointSize():
            self.font_size.setCurrentText(str(int(f.fontPointSize())))

    def heading(self, level: int) -> None:
        c = self.edit.textCursor()
        bf = c.blockFormat()
        bf.setHeadingLevel(0 if bf.headingLevel() == level else level)
        c.setBlockFormat(bf)
        cf = QTextCharFormat()
        on = bf.headingLevel() == level
        cf.setFontPointSize({1: 20, 2: 16}[level] if on else 14)
        cf.setFontWeight(QFont.Bold if on else QFont.Normal)
        cf.setForeground(QColor(ACCENT if on and level == 1 else "#222"))
        c = self.edit.textCursor()
        c.movePosition(QTextCursor.StartOfBlock)
        c.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
        c.mergeCharFormat(cf)
        self.edit.mergeCurrentCharFormat(cf)

    def make_list(self, style) -> None:
        c = self.edit.textCursor()
        lst = c.currentList()
        if lst and lst.format().style() == style:
            bf = c.blockFormat()
            lst.remove(c.block())
            bf.setIndent(0)
            c.setBlockFormat(bf)
        else:
            c.createList(style)

    def add_box(self) -> None:
        c = self.edit.textCursor()
        c.movePosition(QTextCursor.StartOfBlock)
        t = QTextCursor(c)
        t.movePosition(QTextCursor.NextCharacter, QTextCursor.KeepAnchor)
        if t.selectedText() in (BOX, TICK):
            t.movePosition(QTextCursor.NextCharacter, QTextCursor.KeepAnchor)
            t.removeSelectedText()
        else:
            c.insertText(BOX + " ")
        self.edit.setFocus()

    def toggle_box(self, sel: QTextCursor) -> None:
        ticked = sel.selectedText() == BOX
        sel.beginEditBlock()
        sel.insertText(TICK if ticked else BOX)
        line = QTextCursor(sel)
        line.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
        f = QTextCharFormat()
        f.setFontStrikeOut(ticked)
        f.setForeground(QColor("#888") if ticked else QBrush())
        line.mergeCharFormat(f)
        sel.endEditBlock()

    def set_tag(self, key: str, on: bool) -> None:
        if not self.page:
            return
        if on and key not in self.page.tags:
            self.page.tags.append(key)
        elif not on and key in self.page.tags:
            self.page.tags.remove(key)
        self.update_tags()
        it = self.pages.currentItem()
        if it:
            it.setText(self.page_item(self.page).text())
        self.touch(page=True)

    def insert_picture(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Insert picture", str(Path.home() / "Pictures"),
                                              "Pictures (*.png *.jpg *.jpeg *.gif *.bmp *.webp *.svg)")
        if path:
            self.insert_image_file(path)

    def insert_image_file(self, path: str | Path) -> None:
        data = Path(path).read_bytes()
        img = QImage()
        if not img.loadFromData(data):
            QMessageBox.warning(self, "Future Notes", "That picture could not be read.")
            return
        self.insert_image_data(data, Path(path).name, img.width())

    def insert_image_obj(self, img: QImage, name: str) -> None:
        from PySide6.QtCore import QBuffer, QIODevice
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "PNG")
        self.insert_image_data(bytes(buf.data()), name, img.width())

    def insert_image_data(self, data: bytes, name: str, width: int) -> None:
        ref = self.nb.add_media(name, data)
        img = QImage()
        img.loadFromData(data)
        self.edit.document().addResource(QTextDocument.ImageResource, QUrl(ref), img)
        c = self.edit.textCursor()
        w = min(width, 560)
        c.insertHtml(f'<img src="{ref}" width="{w}">')
        c.insertBlock()

    def insert_table(self) -> None:
        rows, ok = QInputDialog.getInt(self, "Insert table", "Rows:", 3, 1, 50)
        if not ok:
            return
        cols, ok = QInputDialog.getInt(self, "Insert table", "Columns:", 3, 1, 12)
        if ok:
            self.table(rows, cols)

    def table(self, rows: int, cols: int) -> None:
        f = QTextTableFormat()
        f.setBorder(1)
        f.setBorderBrush(QColor("#e3b8c8"))
        f.setCellPadding(6)
        f.setCellSpacing(0)
        f.setBorderStyle(QTextTableFormat.BorderStyle_Solid)
        self.edit.textCursor().insertTable(rows, cols, f)

    def insert_date(self) -> None:
        self.edit.textCursor().insertText(time.strftime("%A %d %B %Y, %H:%M"))

    def export_page(self, path: str | None = None) -> None:
        if not self.page:
            return
        if not path:
            name = (self.page.title or "Page").replace("/", "-")
            path, _ = QFileDialog.getSaveFileName(self, "Export page", str(Path.home() / "Documents" / f"{name}.pdf"),
                                                  "PDF (*.pdf);;Web page (*.html);;Text (*.txt)")
        if not path:
            return
        self.flush()
        doc = self.edit.document().clone()
        c = QTextCursor(doc)
        c.movePosition(QTextCursor.Start)
        hf = QTextCharFormat()
        hf.setFontPointSize(22)
        hf.setFontWeight(QFont.Bold)
        c.insertText((self.page.title or "Untitled page") + "\n", hf)
        if path.lower().endswith(".html"):
            Path(path).write_text(doc.toHtml(), encoding="utf-8")
        elif path.lower().endswith(".txt"):
            Path(path).write_text(doc.toPlainText(), encoding="utf-8")
        else:
            pr = QPrinter(QPrinter.HighResolution)
            pr.setOutputFormat(QPrinter.PdfFormat)
            pr.setPageSize(QPageSize(QPageSize.A4))
            pr.setOutputFileName(path)
            doc.print_(pr)

    # ----- search -----
    def run_search(self, text: str) -> None:
        tag = self.tag_filter.currentData()
        if not text.strip() and not tag:
            self.show_section(self.sections.currentRow(), self.page.id if self.page else None)
            return
        self.flush()
        hits = self.nb.search(text, tag)
        self.pages_cap.setText(f"  {len(hits)} RESULT(S)")
        self.pages.setStyleSheet("")
        self.pages.blockSignals(True)
        self.pages.clear()
        for h in hits:
            it = self.page_item(h.page, f"{h.section.title}: {h.snippet}")
            it.setIcon(swatch(h.section.colour))
            self.pages.addItem(it)
        self.pages.blockSignals(False)
        if hits:
            self.pages.setCurrentRow(0)
            self.highlight(text)

    def highlight(self, text: str) -> None:
        if text.strip():
            self.edit.moveCursor(QTextCursor.Start)
            self.edit.find(text.strip())

    def closeEvent(self, e) -> None:
        if not self.save():
            if QMessageBox.question(self, "Future Notes", "Close without saving?") != QMessageBox.Yes:
                e.ignore()
                return
        self.remember()
        super().closeEvent(e)


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    _look.apply(app, ACCENT)
    app.setApplicationName("Future Notes")
    app.setDesktopFileName("future-notes")
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    w = Notes(args[0] if args else None)
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
