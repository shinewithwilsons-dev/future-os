"""The Future OS look, shared by Future apps: colours, type, shapes and a Qt style sheet.

Apps call `theme.apply(app)` to follow the user's choice (light/dark and accent),
saved by Future Welcome in ~/.config/future-os/look.json.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

# Accent colours offered everywhere (name: hex). Sunrise is the Future OS brand colour.
ACCENTS = {
    "Sunrise": "#f26b3a",
    "Ocean": "#1e88e5",
    "Lagoon": "#00897b",
    "Forest": "#2e7d32",
    "Berry": "#c2185b",
    "Violet": "#6d4bd8",
    "Graphite": "#546e7a",
}
FONT = "Inter"            # interface
MONO = "JetBrains Mono"   # code
RADIUS = 10

PALETTES = {
    "light": {"bg": "#f6f7f9", "surface": "#ffffff", "raised": "#ffffff", "line": "#e2e5ea", "ink": "#16191d",
              "muted": "#5d6673", "faint": "#8a93a0"},
    "dark": {"bg": "#14171c", "surface": "#1c2027", "raised": "#242a33", "line": "#323944", "ink": "#eef1f5",
             "muted": "#a9b2be", "faint": "#7d8693"},
}


def config_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "future-os"


@dataclass
class Look:
    mode: str = "light"          # light | dark
    accent: str = "Sunrise"
    wallpaper: str = ""

    @property
    def accent_hex(self) -> str:
        return ACCENTS.get(self.accent, self.accent if self.accent.startswith("#") else ACCENTS["Sunrise"])

    @property
    def colours(self) -> dict:
        return {**PALETTES["dark" if self.mode == "dark" else "light"], "accent": self.accent_hex,
                "on_accent": "#ffffff", "accent_soft": mix(self.accent_hex, PALETTES[self.mode if self.mode in PALETTES else "light"]["surface"], 0.16)}


def mix(a: str, b: str, amount: float) -> str:
    """amount of colour a over colour b."""
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(y + (x - y) * amount):02x}" for x, y in zip(ca, cb))


def load() -> Look:
    try:
        d = json.loads((config_dir() / "look.json").read_text())
        return Look(**{k: v for k, v in d.items() if k in Look.__dataclass_fields__})
    except (OSError, ValueError, TypeError):
        return Look()


def save(look: Look) -> None:
    p = config_dir() / "look.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(asdict(look), indent=1))


def tick_image(colour: str) -> str:
    """A tick mark for ticked boxes, as an SVG file (Qt style sheets need a file for the glyph)."""
    d = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "future-os"
    p = d / f"tick-{colour.lstrip('#')}.svg"
    if not p.exists():
        try:
            d.mkdir(parents=True, exist_ok=True)
            p.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" width="20" height="20">'
                         f'<path d="M4.5 10.5l3.5 3.5 7.5-8" fill="none" stroke="{colour}" stroke-width="2.6" '
                         'stroke-linecap="round" stroke-linejoin="round"/></svg>')
        except OSError:
            return ""
    return p.as_posix()


def stylesheet(look: Look | None = None) -> str:
    c = (look or load()).colours
    tick = tick_image(c['on_accent'])
    return f"""
    QWidget {{ font-family: "{FONT}", "Noto Sans", sans-serif; font-size: 14px; color: {c['ink']}; }}
    QMainWindow, QDialog, #page {{ background: {c['bg']}; }}
    QLabel {{ background: transparent; }}
    QLabel[role="title"] {{ font-size: 30px; font-weight: 700; }}
    QLabel[role="subtitle"] {{ font-size: 15px; color: {c['muted']}; }}
    QLabel[role="muted"] {{ color: {c['muted']}; }}
    QFrame[role="card"] {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: {RADIUS}px; }}
    QFrame[role="card"][selected="true"] {{ border: 2px solid {c['accent']}; background: {c['accent_soft']}; }}
    QPushButton {{ background: {c['raised']}; border: 1px solid {c['line']}; border-radius: 8px; padding: 8px 16px; }}
    QPushButton:hover {{ border-color: {c['accent']}; }}
    QPushButton[role="primary"] {{ background: {c['accent']}; color: {c['on_accent']}; border: none; font-weight: 600; padding: 9px 22px; }}
    QPushButton[role="primary"]:hover {{ background: {mix(c['accent'], '#000000', 0.88)}; }}
    QPushButton[role="primary"]:disabled {{ background: {c['line']}; color: {c['faint']}; }}
    QPushButton[role="link"] {{ background: transparent; border: none; color: {c['accent']}; padding: 4px; font-weight: 600; }}
    QLineEdit, QComboBox, QSpinBox {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 8px; padding: 7px 10px; }}
    QLineEdit:focus, QComboBox:focus {{ border: 2px solid {c['accent']}; }}
    QCheckBox {{ spacing: 10px; }}
    QCheckBox::indicator {{ width: 20px; height: 20px; border-radius: 5px; border: 2px solid {c['faint']}; background: {c['surface']}; }}
    QCheckBox::indicator:checked {{ background: {c['accent']}; border-color: {c['accent']}; image: url("{tick}"); }}
    QListWidget {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: {RADIUS}px; outline: 0; }}
    QListWidget::item {{ padding: 8px; border-radius: 6px; }}
    QListWidget::item:selected {{ background: {c['accent_soft']}; color: {c['ink']}; }}
    QProgressBar {{ background: {c['line']}; border: none; border-radius: 4px; height: 8px; text-align: center; color: transparent; }}
    QProgressBar::chunk {{ background: {c['accent']}; border-radius: 4px; }}
    QScrollArea {{ background: transparent; border: none; }}
    /* focus rings last, so no later rule hides them; ink colour so they show on every accent */
    QPushButton:focus {{ outline: none; border: 2px solid {c['ink']}; }}
    QPushButton[role="primary"]:focus {{ border: 2px solid {c['ink']}; }}
    QPushButton[role="link"]:focus {{ border: 2px dotted {c['accent']}; border-radius: 6px; }}
    QCheckBox:focus {{ color: {c['accent']}; }}
    QCheckBox::indicator:focus {{ border-color: {c['ink']}; }}
    QCheckBox::indicator:checked:focus {{ border: 2px solid {c['ink']}; }}
    QFrame[role="card"]:focus {{ border: 2px solid {c['ink']}; }}
    QListWidget:focus {{ border: 2px solid {c['ink']}; }}
    QListWidget::item:selected:focus {{ border: 2px solid {c['accent']}; }}
    """


def app_stylesheet(accent: str, dark: bool = False) -> str:
    """Shared chrome for every Future app: menus, tooltips, scroll bars, progress bars, focus.
    It sets no window or button backgrounds, so each app keeps its own layout and identity colour."""
    c = PALETTES["dark" if dark else "light"]
    soft = mix(accent, c["surface"], 0.18)
    return f"""
    QMenu {{ background: {c['raised']}; color: {c['ink']}; border: 1px solid {c['line']}; border-radius: 8px; padding: 5px; }}
    QMenu::item {{ padding: 6px 26px 6px 22px; border-radius: 5px; }}
    QMenu::item:selected {{ background: {soft}; color: {c['ink']}; }}
    QMenu::item:disabled {{ color: {c['faint']}; }}
    QMenu::separator {{ height: 1px; background: {c['line']}; margin: 4px 8px; }}
    QToolTip {{ background: {c['ink'] if not dark else c['raised']}; color: {c['surface'] if not dark else c['ink']};
                border: none; border-radius: 6px; padding: 5px 8px; }}
    QScrollBar:vertical {{ background: transparent; width: 11px; margin: 2px; }}
    QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 2px; }}
    QScrollBar::handle {{ background: {mix(c['faint'], c['bg'], 0.55)}; border-radius: 4px; min-height: 28px; min-width: 28px; }}
    QScrollBar::handle:hover {{ background: {accent}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
    QProgressBar {{ border: none; border-radius: 4px; background: {c['line']}; text-align: center; }}
    QProgressBar::chunk {{ background: {accent}; border-radius: 4px; }}
    QMessageBox QPushButton, QDialogButtonBox QPushButton {{ min-width: 76px; padding: 6px 14px; border-radius: 7px;
        border: 1px solid {c['line']}; background: {c['raised']}; color: {c['ink']}; }}
    QMessageBox QPushButton:default, QDialogButtonBox QPushButton:default {{ background: {accent}; color: #ffffff; border: none; font-weight: 600; }}
    """


def apply_app(app, accent: str | None = None, dark: bool | None = None) -> Look:
    """Give a Future app the shared look. accent: the app's own colour (default: the user's).
    dark: force a mode (Studio apps are always dark); default follows the user's choice."""
    from PySide6.QtGui import QColor, QFont, QPalette
    look = load()
    accent = accent or look.accent_hex
    follow = dark is None
    if follow:
        dark = look.mode == "dark"
    f = QFont(FONT)
    f.setPointSizeF(max(app.font().pointSizeF(), 10.0))
    app.setFont(f)
    pal = app.palette()
    pal.setColor(QPalette.Highlight, QColor(accent))
    pal.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    pal.setColor(QPalette.Link, QColor(accent))
    app.setPalette(pal)
    app.setStyleSheet(app_stylesheet(accent, dark) + app.styleSheet())
    if dark and follow:
        enable_dark(app)
    return look


# ---- dark mode for apps whose own styles were written for a light window ----------------------
import colorsys as _colorsys
import re as _re

_HEX = _re.compile(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
_DECL = _re.compile(r"([a-zA-Z-]+)(\s*:\s*)([^;{}]+)")
_NAMED = {"white": "#ffffff", "black": "#000000", "whitesmoke": "#f5f5f5", "lightgray": "#d3d3d3",
          "lightgrey": "#d3d3d3", "gray": "#808080", "grey": "#808080", "#fff": "#ffffff", "#000": "#000000"}
_TEXT_PROPS = ("color", "selection-color")


def _dark_hex(hexcol: str, text: bool) -> str:
    h = hexcol.lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    hue, light, sat = _colorsys.rgb_to_hls(r, g, b)
    if text:
        if light >= 0.5:          # already light text (often on a coloured button): keep
            return "#" + h
        light = 0.93 - light * 0.5
    else:
        if light < 0.5 or (sat > 0.45 and light < 0.82):   # dark or a real colour (accent, badge): keep
            return "#" + h
        light = 0.09 + (1 - light) * 0.9                     # white -> 9 %, pale grey -> a bit lighter
        sat = min(sat, 0.35)
    r, g, b = _colorsys.hls_to_rgb(hue, max(0, min(1, light)), sat)
    return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))


def darken_css(css: str) -> str:
    """Turn a style sheet written for a light window into a dark one: light backgrounds and borders
    become dark, dark text becomes light. Accent colours and text on coloured buttons stay as they are."""
    def decl(m):
        prop, sep, value = m.group(1).lower(), m.group(2), m.group(3)
        text = prop in _TEXT_PROPS
        if not (text or "background" in prop or "border" in prop or prop.endswith("-color") or prop == "gridline-color"):
            return m.group(0)
        def word(w):
            return _dark_hex(_NAMED[w.group(0).lower()], text)
        value = _re.sub(r"\b(white|black|whitesmoke|lightgr[ae]y|gr[ae]y)\b", word, value, flags=_re.I)
        value = _HEX.sub(lambda x: _dark_hex(x.group(0), text), value)
        return f"{m.group(1)}{sep}{value}"
    return _DECL.sub(decl, css)


_dark_on = False


def enable_dark(app) -> None:
    """Dark mode for an app: Fusion style with the Future dark palette, and every style sheet the
    app sets afterwards passes through darken_css. Documents (pages, slides, canvases) keep their own colours."""
    global _dark_on
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QStyleFactory, QWidget
    c = PALETTES["dark"]
    app.setStyle(QStyleFactory.create("Fusion"))
    pal = QPalette()
    for role, col in ((QPalette.Window, c["bg"]), (QPalette.WindowText, c["ink"]), (QPalette.Base, c["surface"]),
                      (QPalette.AlternateBase, c["raised"]), (QPalette.Text, c["ink"]), (QPalette.Button, c["raised"]),
                      (QPalette.ButtonText, c["ink"]), (QPalette.ToolTipBase, c["raised"]), (QPalette.ToolTipText, c["ink"]),
                      (QPalette.PlaceholderText, c["faint"]), (QPalette.Mid, c["line"]), (QPalette.Dark, "#0d0f12"),
                      (QPalette.Light, c["line"]), (QPalette.Midlight, c["raised"]), (QPalette.Shadow, "#000000"),
                      (QPalette.BrightText, "#ffffff")):
        pal.setColor(role, QColor(col))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor(c["faint"]))
    pal.setColor(QPalette.Disabled, QPalette.WindowText, QColor(c["faint"]))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(c["faint"]))
    hl = app.palette().color(QPalette.Highlight)
    pal.setColor(QPalette.Highlight, hl)
    pal.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    pal.setColor(QPalette.Link, hl)
    app.setPalette(pal)
    if not _dark_on:
        original = QWidget.setStyleSheet

        def set_dark(widget, css):
            return original(widget, darken_css(css) if css else css)
        QWidget.setStyleSheet = set_dark
        _dark_on = True
    app.setStyleSheet(darken_css(app.styleSheet()))


def adapt(colour: str, text: bool = False) -> str:
    """A colour for painting code: unchanged in light mode, remapped like darken_css in dark mode."""
    if not _dark_on:
        return colour
    c = _NAMED.get(colour.lower(), colour)
    return _dark_hex(c, text) if _HEX.fullmatch(c) else colour


def is_dark() -> bool:
    return _dark_on


def apply(app, look: Look | None = None) -> Look:
    look = look or load()
    app.setStyleSheet(stylesheet(look))
    return look
