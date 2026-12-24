"""Future Music's own line icons (24×24, drawn here as SVG), tinted to any colour."""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

S = 'fill="none" stroke="C" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"'
F = 'fill="C"'

PATHS = {
    "play": f'<path {F} d="M8 5.5v13a1 1 0 0 0 1.5.86l10.5-6.5a1 1 0 0 0 0-1.72L9.5 4.64A1 1 0 0 0 8 5.5z"/>',
    "pause": f'<rect {F} x="6" y="5" width="4" height="14" rx="1.2"/><rect {F} x="14" y="5" width="4" height="14" rx="1.2"/>',
    "next": f'<path {F} d="M5 6.2v11.6a.9.9 0 0 0 1.4.75l8.3-5.8a.9.9 0 0 0 0-1.5L6.4 5.45A.9.9 0 0 0 5 6.2z"/><rect {F} x="16.5" y="5" width="2.6" height="14" rx="1.1"/>',
    "previous": f'<path {F} d="M19 6.2v11.6a.9.9 0 0 1-1.4.75l-8.3-5.8a.9.9 0 0 1 0-1.5l8.3-5.8A.9.9 0 0 1 19 6.2z"/><rect {F} x="4.9" y="5" width="2.6" height="14" rx="1.1"/>',
    "shuffle": f'<path {S} d="M3 7h3.5c2 0 3.2 1 4.3 2.7l2.4 4.6c1.1 1.7 2.3 2.7 4.3 2.7H21"/><path {S} d="M3 17h3.5c1.4 0 2.4-.5 3.2-1.4M13.8 8.4c.8-.9 1.8-1.4 3.2-1.4H21"/><path {S} d="M18 4l3 3-3 3M18 14l3 3-3 3"/>',
    "repeat": f'<path {S} d="M4 11V9a3 3 0 0 1 3-3h12"/><path {S} d="M16 3l3 3-3 3"/><path {S} d="M20 13v2a3 3 0 0 1-3 3H5"/><path {S} d="M8 21l-3-3 3-3"/>',
    "repeat-one": f'<path {S} d="M4 11V9a3 3 0 0 1 3-3h12"/><path {S} d="M16 3l3 3-3 3"/><path {S} d="M20 13v2a3 3 0 0 1-3 3H5"/><path {S} d="M8 21l-3-3 3-3"/><path {S} d="M11 10.5l1.5-1v5"/>',
    "heart": f'<path {S} d="M12 20s-7-4.4-8.6-8.6C2.2 8.2 4.3 5 7.4 5c2 0 3.6 1.2 4.6 2.8C13 6.2 14.6 5 16.6 5c3.1 0 5.2 3.2 4 6.4C19 15.6 12 20 12 20z"/>',
    "heart-filled": f'<path {F} d="M12 20s-7-4.4-8.6-8.6C2.2 8.2 4.3 5 7.4 5c2 0 3.6 1.2 4.6 2.8C13 6.2 14.6 5 16.6 5c3.1 0 5.2 3.2 4 6.4C19 15.6 12 20 12 20z"/>',
    "download": f'<path {S} d="M12 4v11M7.5 10.5L12 15l4.5-4.5"/><path {S} d="M5 19h14"/>',
    "lyrics": f'<path {S} d="M4 6h11M4 10h16M4 14h9M4 18h13"/><circle {F} cx="19" cy="16.5" r="2"/><path {S} d="M21 16.5V10"/>',
    "queue": f'<path {S} d="M4 6h12M4 11h12M4 16h7"/><path {F} d="M15 14v6l5-3z"/>',
    "volume": f'<path {F} d="M4 9.5v5a1 1 0 0 0 1 1h3l4.3 3.6a.8.8 0 0 0 1.3-.6V5.5a.8.8 0 0 0-1.3-.6L8 8.5H5a1 1 0 0 0-1 1z"/><path {S} d="M16.5 9a4 4 0 0 1 0 6M19 6.5a7.5 7.5 0 0 1 0 11"/>',
    "volume-off": f'<path {F} d="M4 9.5v5a1 1 0 0 0 1 1h3l4.3 3.6a.8.8 0 0 0 1.3-.6V5.5a.8.8 0 0 0-1.3-.6L8 8.5H5a1 1 0 0 0-1 1z"/><path {S} d="M17 9.5l5 5M22 9.5l-5 5"/>',
    "home": f'<path {S} d="M4 11l8-6.5 8 6.5"/><path {S} d="M6 9.5V19a1 1 0 0 0 1 1h3.5v-5h3v5H17a1 1 0 0 0 1-1V9.5"/>',
    "search": f'<circle {S} cx="10.5" cy="10.5" r="6"/><path {S} d="M15 15l5 5"/>',
    "radio": f'<rect {S} x="3" y="8" width="18" height="12" rx="2.5"/><path {S} d="M7 8l9-4"/><circle {S} cx="15.5" cy="14" r="2.6"/><path {S} d="M6.5 12.5h3M6.5 15.5h3"/>',
    "podcast": f'<rect {S} x="9" y="3" width="6" height="11" rx="3"/><path {S} d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M9 21h6"/>',
    "liked": f'<path {F} d="M12 20s-7-4.4-8.6-8.6C2.2 8.2 4.3 5 7.4 5c2 0 3.6 1.2 4.6 2.8C13 6.2 14.6 5 16.6 5c3.1 0 5.2 3.2 4 6.4C19 15.6 12 20 12 20z"/>',
    "downloads": f'<circle {S} cx="12" cy="12" r="8.5"/><path {S} d="M12 7.5v8M8.8 12.5L12 15.7l3.2-3.2"/>',
    "folder": f'<path {S} d="M3.5 7.5a2 2 0 0 1 2-2h4l2 2.2h7a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/><circle {S} cx="11" cy="14.5" r="1.8"/><path {S} d="M12.8 14.5V10l2.7.8"/>',
    "plus": f'<path {S} d="M12 5v14M5 12h14"/>',
    "equaliser": f'<path {S} d="M6 4v16M12 4v16M18 4v16"/><rect {F} x="3.5" y="12" width="5" height="2.6" rx="1.3"/><rect {F} x="9.5" y="7" width="5" height="2.6" rx="1.3"/><rect {F} x="15.5" y="14.5" width="5" height="2.6" rx="1.3"/>',
    "artist": f'<circle {S} cx="12" cy="8.5" r="3.8"/><path {S} d="M4.5 20c.8-3.6 3.8-5.8 7.5-5.8s6.7 2.2 7.5 5.8"/>',
    "album": f'<circle {S} cx="12" cy="12" r="8.5"/><circle {S} cx="12" cy="12" r="2.4"/><path {S} d="M12 3.5a8.5 8.5 0 0 1 6 2.5"/>',
    "song-radio": f'<circle {F} cx="12" cy="12" r="2"/><path {S} d="M8.5 8.5a5 5 0 0 0 0 7M15.5 8.5a5 5 0 0 1 0 7M5.6 5.6a9 9 0 0 0 0 12.8M18.4 5.6a9 9 0 0 1 0 12.8"/>',
    "music": f'<path {F} d="M9 6.5v8.7a3 3 0 1 0 2 2.8V9.6l7-1.8v5.4a3 3 0 1 0 2 2.8V4.5z"/>',
    "import": f'<path {S} d="M4 6h10M4 11h7M4 16h5"/><path {S} d="M17 9v10M13.5 15.5L17 19l3.5-3.5"/>',
    "smart-most": f'<path {S} d="M5 20V13M10 20V8M15 20v-5M20 20V4"/>',
    "smart-added": f'<rect {S} x="3.5" y="5" width="17" height="15" rx="2.5"/><path {S} d="M3.5 9.5h17M8 3v4M16 3v4M12 12.5v5M9.5 15h5"/>',
    "smart-lately": f'<circle {S} cx="12" cy="12" r="8.5"/><path {S} d="M12 7v5l3 2"/><path {S} d="M3.5 4.5v4h4"/>',
    "smart-liked": f'<rect {S} x="3.5" y="5" width="17" height="15" rx="2.5"/><path {S} d="M8 3v4M16 3v4"/><path {F} d="M12 18s-3.6-2.3-4.4-4.4c-.6-1.6.5-3.3 2.1-3.3 1 0 1.8.6 2.3 1.4.5-.8 1.3-1.4 2.3-1.4 1.6 0 2.7 1.7 2.1 3.3C15.6 15.7 12 18 12 18z"/>',
    "sleep": f'<path {S} d="M19.5 14.5A8 8 0 0 1 9.5 4.5a8 8 0 1 0 10 10z"/><path {S} d="M14 4h4l-4 4h4"/>',
    "stop-after": f'<rect {S} x="4" y="4" width="16" height="16" rx="3"/><rect {F} x="9" y="9" width="6" height="6" rx="1"/>',
    "mini": f'<rect {S} x="3" y="4" width="18" height="16" rx="2.5"/><rect {F} x="11" y="12" width="8" height="6" rx="1.2"/>',
    "expand": f'<path {S} d="M14 4h6v6M10 20H4v-6M20 4l-7 7M4 20l7-7"/>',
    "keep-downloaded": f'<path {S} d="M7 18.5a4.5 4.5 0 0 1-.6-8.96A6 6 0 0 1 18 8.5a4 4 0 0 1-.5 7.97"/><path {S} d="M12 11v9M9 17l3 3 3-3"/>',
    "storage": f'<rect {S} x="3.5" y="5" width="17" height="6" rx="2"/><rect {S} x="3.5" y="13" width="17" height="6" rx="2"/><circle {F} cx="7.5" cy="8" r="1.1"/><circle {F} cx="7.5" cy="16" r="1.1"/>',
    "orb": f'<circle {S} cx="12" cy="12" r="8.5"/><circle {F} cx="12" cy="12" r="3.2"/><path {S} d="M5.5 8.5c2 1.5 11 1.5 13 0"/>',
    "close": f'<path {S} d="M6 6l12 12M18 6L6 18"/>',
    "back": f'<path {S} d="M14.5 5.5L8 12l6.5 6.5"/>',
    "forward": f'<path {S} d="M9.5 5.5L16 12l-6.5 6.5"/>',
    "fullscreen": f'<path {S} d="M4 9V5.5A1.5 1.5 0 0 1 5.5 4H9M15 4h3.5A1.5 1.5 0 0 1 20 5.5V9M20 15v3.5a1.5 1.5 0 0 1-1.5 1.5H15M9 20H5.5A1.5 1.5 0 0 1 4 18.5V15"/>',
    "fullscreen-exit": f'<path {S} d="M9 4v3.5A1.5 1.5 0 0 1 7.5 9H4M20 9h-3.5A1.5 1.5 0 0 1 15 7.5V4M15 20v-3.5a1.5 1.5 0 0 1 1.5-1.5H20M4 15h3.5A1.5 1.5 0 0 1 9 16.5V20"/>',
    "now-playing": f'<rect {S} x="3" y="4" width="18" height="16" rx="2.5"/><rect {F} x="12.5" y="7" width="5.5" height="5.5" rx="1"/><path {S} d="M13 16h5"/>',
    "library": f'<path {S} d="M5 4v16M10 4v16"/><path {S} d="M14.5 4.8l4.6 14.6"/>',
    "more": f'<circle {F} cx="5.5" cy="12" r="1.8"/><circle {F} cx="12" cy="12" r="1.8"/><circle {F} cx="18.5" cy="12" r="1.8"/>',
    "clock": f'<circle {S} cx="12" cy="12" r="8.5"/><path {S} d="M12 7.5V12l3 2"/>',
    "check": f'<circle {F} cx="12" cy="12" r="10"/><path fill="none" stroke="#111111" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" d="M7.5 12.3l3 3 6-6.3"/>',
    "playing": f'<rect {F} x="4" y="9" width="3" height="11" rx="1"/><rect {F} x="10.5" y="4" width="3" height="16" rx="1"/><rect {F} x="17" y="12" width="3" height="8" rx="1"/>',
    "keyboard": f'<rect {S} x="2.5" y="6" width="19" height="12" rx="2"/><path {S} d="M6 10h.01M9.5 10h.01M13 10h.01M16.5 10h.01M8 14.5h8"/>',
    "collapse": f'<path {S} d="M5 4v16"/><path {S} d="M17 7l-5 5 5 5"/>',
    "grid": f'<rect {S} x="4" y="4" width="6.5" height="6.5" rx="1.2"/><rect {S} x="13.5" y="4" width="6.5" height="6.5" rx="1.2"/><rect {S} x="4" y="13.5" width="6.5" height="6.5" rx="1.2"/><rect {S} x="13.5" y="13.5" width="6.5" height="6.5" rx="1.2"/>',
    "link": f'<path {S} d="M10 14a4 4 0 0 0 5.7 0l3.1-3.1a4 4 0 0 0-5.7-5.7L11.6 6.7"/><path {S} d="M14 10a4 4 0 0 0-5.7 0l-3.1 3.1a4 4 0 0 0 5.7 5.7l1.5-1.5"/>',
}

_cache: dict[tuple, QIcon] = {}


def svg(name: str, colour: str) -> bytes:
    body = PATHS[name].replace('"C"', f'"{colour}"')
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">{body}</svg>'.encode()


def pixmap(name: str, colour: str, size: int = 24, scale: float = 2.0) -> QPixmap:
    px = int(size * scale)
    pm = QPixmap(px, px)
    pm.fill(Qt.transparent)
    r = QSvgRenderer(QByteArray(svg(name, colour)))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    r.render(p, QRectF(0, 0, px, px))
    p.end()
    pm.setDevicePixelRatio(scale)
    return pm


def icon(name: str, colour: str = "#9aa3b2", active: str | None = None, checked: str | None = None) -> QIcon:
    """An icon in `colour`, brighter (`active`) on hover, and in `checked` colour when a button is switched on."""
    key = (name, colour, active, checked)
    if key in _cache:
        return _cache[key]
    ic = QIcon()
    ic.addPixmap(pixmap(name, colour), QIcon.Normal, QIcon.Off)
    ic.addPixmap(pixmap(name, active or colour), QIcon.Active, QIcon.Off)
    ic.addPixmap(pixmap(name, checked or active or colour), QIcon.Normal, QIcon.On)
    ic.addPixmap(pixmap(name, checked or active or colour), QIcon.Active, QIcon.On)
    ic.addPixmap(pixmap(name, "#4a505c"), QIcon.Disabled, QIcon.Off)
    _cache[key] = ic
    return ic
