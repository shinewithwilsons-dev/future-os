"""The shared Future OS look (from Future Welcome's theme), with a safe fallback when it is not installed."""
from __future__ import annotations

try:
    from future_welcome import theme
except ImportError:          # app used on its own, outside Future OS
    theme = None

SUNRISE = "#f26b3a"


def apply(app, accent: str | None = None, dark: bool | None = None):
    """Shared font, menus, tooltips, scroll bars and highlight colour. Returns the user's Look, or None."""
    if theme is None:
        return None
    return theme.apply_app(app, accent, dark)


def user_dark() -> bool:
    return theme is not None and theme.load().mode == "dark"


LIGHT = {"bg": "#f6f7f9", "surface": "#ffffff", "raised": "#ffffff", "line": "#e2e5ea", "ink": "#16191d",
         "muted": "#5d6673", "faint": "#8a93a0", "accent": SUNRISE}


def colours() -> dict:
    """The user's palette (light or dark) and accent colour."""
    if theme is None:
        return dict(LIGHT)
    return theme.load().colours


def col(colour: str, text: bool = False) -> str:
    """Colour for painting code that follows dark mode (backgrounds go dark, text goes light)."""
    return theme.adapt(colour, text) if theme is not None else colour
