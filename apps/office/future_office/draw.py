"""Future Draw: diagrams, flyers and posters (.mydraw) for Future Office.

Future Draw shares Future Slides' drawing engine. A .mydraw file is the same ZIP layout as
.myslides (mimetype, meta.json, slides.json holding the pages, media/) with its own mimetype.
"""
from __future__ import annotations

import sys
from pathlib import Path

from . import look as _look
from PySide6.QtCore import QRectF, QSize
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication, QGraphicsScene, QMenu, QToolButton, QWidget

from . import deck as D
from .slides import Slides, build_scene, render_slide
from .writer import Group, big, icon, small, tab_page

APP = "Future Draw"

PAGE_SIZES = {                      # pixels at 96 dpi
    "A4": (794, 1123), "A3": (1123, 1587), "A5": (559, 794), "Letter": (816, 1056),
    "Poster (A2)": (1587, 2245), "Square social post": (1080, 1080), "Widescreen (16:9)": (1280, 720),
}


class Drawing(D.Deck):
    MIME = "application/x-future-mydraw"
    FORMAT = "mydraw"
    NAME = APP

    @classmethod
    def blank(cls) -> "Drawing":
        d = cls(size=PAGE_SIZES["A4"])
        d.slides.append(D.new_slide("Blank", d.size, d.theme))
        return d


class Draw(Slides):
    count = 0
    APP_NAME, LETTER, ACCENT_C, UNTITLED, ITEM = APP, "D", "#7b1fa2", "Drawing", "page"
    DECK, EXT = Drawing, ".mydraw"
    FILTERS = ("Future Draw drawing (*.mydraw);;PDF (*.pdf);;SVG picture (*.svg);;PNG picture (*.png);;"
               "PowerPoint (*.pptx)")
    OPEN_FILTERS = "Drawings and pictures (*.mydraw *.pptx *.svg *.png *.jpg *.jpeg);;" + FILTERS
    snap_on = grid_on = True

    def __init__(self, path: str | None = None) -> None:
        super().__init__(path)
        self.notes.hide()
        for b in self.findChildren(QToolButton):
            if b.text() in ("▶", "Notes"):          # no slide show or speaker notes in Draw
                b.hide()

    # ---- ribbon ----------------------------------------------------------
    def _tab_list(self) -> list[tuple[QWidget, str]]:
        return [(self._home(), "HOME"), (self._insert(), "INSERT"), (self._page_tab(), "PAGE"),
                (self._view_draw(), "VIEW")]

    def _shape_buttons(self, g: Group, row_: int = 0) -> None:
        shapes = (("rect", "▭", "Rectangle"), ("round", "▢", "Rounded rectangle"), ("ellipse", "◯", "Oval"),
                  ("triangle", "△", "Triangle"), ("diamond", "◇", "Diamond (decision)"),
                  ("hexagon", "⬡", "Hexagon"), ("parallelogram", "▱", "Parallelogram (data)"),
                  ("star", "☆", "Star"), ("callout", "💬", "Speech bubble"), ("arrow", "➔", "Block arrow"))
        for n, (kind, label, tip) in enumerate(shapes):
            g.grid.addWidget(small(label, lambda _=False, k=kind: self.insert_shape(k), tip), row_ + n // 5, n % 5)

    def _connectors(self) -> Group:
        g = Group("Lines")
        for n, (label, kw, tip) in enumerate((("╱", {}, "Line"), ("→", {"arrow_end": True}, "Arrow"),
                                               ("↔", {"arrow_end": True, "arrow_start": True}, "Double arrow"),
                                               ("┄", {"dash": True}, "Dashed line"))):
            g.grid.addWidget(small(label, lambda _=False, k=kw: self.insert_line(**k), tip), n // 2, n % 2)
        return g

    def _insert(self) -> QWidget:
        pg = Group("Pages")
        pg.grid.addWidget(big("New\nPage", icon("list-add"), lambda: self.new_slide("Blank")), 0, 0)
        im = Group("Images")
        im.grid.addWidget(big("Pictures", icon("insert-image"), self.insert_picture), 0, 0)
        sh = Group("Shapes")
        self._shape_buttons(sh)
        txt = Group("Text")
        txt.grid.addWidget(big("Text\nBox", icon("insert-text"), self.insert_textbox), 0, 0)
        return tab_page(pg, im, sh, self._connectors(), txt)

    def _page_tab(self) -> QWidget:
        g = Group("Page Setup")
        sz = big("Size", icon("document-properties"), None)
        m = QMenu(self)
        for name, size in PAGE_SIZES.items():
            m.addAction(f"{name}  ({size[0] * 25.4 / 96:.0f} × {size[1] * 25.4 / 96:.0f} mm)",
                        lambda s=size: self.set_size(s))
        sz.setMenu(m)
        sz.setPopupMode(QToolButton.InstantPopup)
        g.grid.addWidget(sz, 0, 0)
        g.grid.addWidget(big("Orientation", icon("object-rotate-right"), self.flip_orientation,
                             "Swap portrait and landscape"), 0, 1)
        bg = big("Page\nColour", icon("fill-color", "format-fill-color"), None)
        bm = QMenu(self)
        bm.addAction("Colour for this page…", lambda: self.background(False))
        bm.addAction("Colour for all pages…", lambda: self.background(True))
        bm.addAction("Reset", lambda: self.background(None))
        bg.setMenu(bm)
        bg.setPopupMode(QToolButton.InstantPopup)
        g.grid.addWidget(bg, 0, 2)
        th = Group("Colour Schemes")
        for i, (name, t) in enumerate(D.THEMES.items()):
            b = QToolButton()
            b.setText(name)
            b.setFixedSize(74, 50)
            b.setStyleSheet(f"QToolButton {{ background:{t['bg']}; color:{t['title']}; border:1px solid #c8c8c8;"
                            f" border-bottom:6px solid {t['accent']}; font-weight:bold; }}")
            b.clicked.connect(lambda _=False, n=name: self.set_theme(n))
            th.grid.addWidget(b, 0, i)
        return tab_page(g, th)

    def _view_draw(self) -> QWidget:
        g = Group("Show")
        gb = small("Grid", self.set_grid, "Show the dot grid", True)
        gb.setChecked(self.grid_on)
        g.grid.addWidget(gb, 0, 0)
        sb = small("Snap to grid", self.set_snap, "Objects jump to the grid when moved", True)
        sb.setChecked(self.snap_on)
        g.grid.addWidget(sb, 1, 0)
        tb = small("Page panel", lambda on: self.thumbs.setVisible(on), "Show page thumbnails", True)
        tb.setChecked(True)
        g.grid.addWidget(tb, 2, 0)
        z = Group("Zoom")
        z.grid.addWidget(big("Whole\nPage", icon("zoom-fit-best"), lambda: self.set_zoom(0)), 0, 0)
        z.grid.addWidget(big("100%", icon("zoom-original"), lambda: self.set_zoom(1.0)), 0, 1)
        return tab_page(g, z)

    def _thumb_menu(self, pos) -> None:
        m = QMenu(self)
        m.addAction("New Page", lambda: self.new_slide("Blank"))
        m.addAction("Duplicate Page", self.duplicate_slide)
        m.addAction("Delete Page", self.delete_slide)
        m.exec(self.thumbs.mapToGlobal(pos))

    def _shortcuts(self) -> None:
        super()._shortcuts()
        for a in self.actions():
            if a.shortcut().toString() in ("F5", "Shift+F5"):
                self.removeAction(a)

    # ---- drawing -----------------------------------------------------------
    def new_slide(self, layout: str = "Blank") -> None:
        super().new_slide("Blank")

    def set_grid(self, on: bool) -> None:
        self.grid_on = on
        self.view.viewport().update()

    def set_snap(self, on: bool) -> None:
        self.snap_on = on

    def insert_line(self, **kw) -> None:
        w, h = self.deck.size
        t = D.THEMES.get(self.deck.theme, D.THEMES["Clean"])
        self._add(D.new_element("line", w / 2 - 150, h / 2, 300, 0, line=t["title"], line_w=3, **kw))

    def insert_shape(self, kind: str) -> None:
        w, h = self.deck.size
        t = D.THEMES.get(self.deck.theme, D.THEMES["Clean"])
        if kind == "line":
            return self.insert_line()
        self._add(D.new_element(kind, w / 2 - 100, h / 2 - 70, 200, 140, fill=t["accent"], line=None))

    def flip_orientation(self) -> None:
        w, h = self.deck.size
        self.set_size((h, w))

    # ---- files ---------------------------------------------------------
    def open_other(self, p: Path) -> D.Deck:
        ext = p.suffix.lower()
        if ext in (".svg", ".png", ".jpg", ".jpeg"):
            data = p.read_bytes()
            img = QImage.fromData(data)
            if img.isNull():
                raise D.DeckError("That picture could not be read")
            d = Drawing.blank()
            w, h = d.size
            s = min(1.0, (w - 80) / img.width(), (h - 80) / img.height())
            name = d.add_media(data, ext)
            d.slides[0]["elements"].append(D.new_element("image", (w - img.width() * s) / 2,
                                                         (h - img.height() * s) / 2, img.width() * s,
                                                         img.height() * s, media=name))
            return d
        return super().open_other(p)

    def write(self, p: Path) -> bool:
        ext = p.suffix.lower()
        if ext == ".pdf":
            self.export_pdf(str(p))
            return True
        if ext == ".svg":
            self.export_svg(p)
            return True
        if ext == ".png":
            render_slide(self.deck, self.cur, self.deck.size[0] * 2).save(str(p))
            self.statusBar().showMessage(f"Exported {p}", 4000)
            return True
        return super().write(p)

    def export_svg(self, p: Path, page: int | None = None) -> None:
        from PySide6.QtSvg import QSvgGenerator
        w, h = self.deck.size
        gen = QSvgGenerator()
        gen.setFileName(str(p))
        gen.setSize(QSize(w, h))
        gen.setViewBox(QRectF(0, 0, w, h))
        gen.setTitle(self.deck.meta.get("title") or p.stem)
        gen.setDescription("Made with Future Draw")
        scene = QGraphicsScene()
        build_scene(scene, self.deck, self.cur if page is None else page)
        painter = QPainter(gen)
        painter.setRenderHint(QPainter.Antialiasing)
        scene.render(painter, QRectF(0, 0, w, h), QRectF(0, 0, w, h))
        painter.end()
        self.statusBar().showMessage(f"Exported {p}", 4000)


_windows: list[Draw] = []


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QApplication.instance() or QApplication(argv)
    _look.apply(app, None)
    app.setApplicationName(APP)
    app.setOrganizationName("Future OS")
    app.setDesktopFileName("future-draw")
    files = [a for a in argv[1:] if not a.startswith("-")]
    for f in files or [None]:
        w = Draw(f)
        w.show()
        _windows.append(w)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
