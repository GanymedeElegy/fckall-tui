# -*- coding: utf-8 -*-
"""Палитра Gruvbox (Dark / Light / Mono) и фирменный ASCII-логотип F#CK ALL."""

from textual.theme import Theme

_LOGO_LINES = (
    r" _____    _  _     ____  _  __      _     _      _     ",
    r"|  ___| _| || |_  / ___|| |/ /     / \   | |    | |    ",
    r"| |_   |_  ..  _|| |    | ' /     / _ \  | |    | |    ",
    r"|  _|  |_  ..  _|| |___ | . \    / ___ \ | |___ | |___ ",
    r"|_|      |_||_|   \____||_|\_\  /_/   \_\|_____||_____|",
)
_LOGO_WIDTH = max(len(line) for line in _LOGO_LINES)
ASCII_LOGO = "\n".join(line.ljust(_LOGO_WIDTH) for line in _LOGO_LINES)

ASCII_LOGO_COMPACT = "[F#CK ALL]"

GRUVBOX_DARK = Theme(
    name="gruvbox-dark",
    primary="#d79921",
    secondary="#689d6a",
    accent="#fabd2f",
    foreground="#ebdbb2",
    background="#1d2021",
    surface="#282828",
    panel="#32302f",
    success="#b8bb26",
    warning="#fe8019",
    error="#fb4934",
    dark=True,
    variables={
        "border": "#504945",
        "border-blurred": "#3c3836",
        "text-muted": "#a89984",
        "block-cursor-background": "#d79921",
        "block-cursor-foreground": "#1d2021",
    },
)

GRUVBOX_LIGHT = Theme(
    name="gruvbox-light",
    primary="#b57614",
    secondary="#427b58",
    accent="#af3a03",
    foreground="#3c3836",
    background="#fbf1c7",
    surface="#f2e5bc",
    panel="#ebdbb2",
    success="#79740e",
    warning="#af3a03",
    error="#9d0006",
    dark=False,
    variables={
        "border": "#bdae93",
        "border-blurred": "#d5c4a1",
        "text-muted": "#665c54",
    },
)

GRUVBOX_MONO = Theme(
    name="gruvbox-mono",
    primary="#d0d0d0",
    secondary="#b0b0b0",
    accent="#ffffff",
    foreground="#e0e0e0",
    background="#000000",
    surface="#121212",
    panel="#1c1c1c",
    success="#e0e0e0",
    warning="#d0d0d0",
    error="#ffffff",
    dark=True,
    variables={
        "border": "#808080",
        "border-blurred": "#505050",
        "text-muted": "#9a9a9a",
    },
)

THEMES = {
    "dark": GRUVBOX_DARK,
    "light": GRUVBOX_LIGHT,
    "mono": GRUVBOX_MONO,
}


def resolve_theme_name(db_theme: str, no_color: bool = False) -> str:
    if no_color:
        return "gruvbox-mono"
    if db_theme == "light":
        return "gruvbox-light"
    return "gruvbox-dark"
