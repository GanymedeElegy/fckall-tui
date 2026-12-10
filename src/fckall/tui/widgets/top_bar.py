# -*- coding: utf-8 -*-
"""Компактная 2-строчная верхняя навигация: 4 группы + разделы текущей группы."""

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import Static

from fckall.tui.navigation import GROUPS, SECTION_BY_ID, sections_in_group
from fckall.tui.theme import ASCII_LOGO_COMPACT


class TopBar(Vertical):
    """Двухстрочная верхняя панель (занимает 2 строки на 80×24)."""

    def __init__(self, ascii_mode: bool = False):
        super().__init__(id="top-bar")
        self.ascii_mode = ascii_mode
        self._active_section_id = "dashboard"
        self._badges: dict[str, int] = {}

    def compose(self) -> ComposeResult:
        yield Static("", id="top-groups-row")
        yield Static("", id="top-sections-row")

    def update_state(self, active_section_id: str, badges: dict[str, int], compact: bool = False) -> None:
        self._active_section_id = active_section_id
        self._badges = badges or {}
        sec = SECTION_BY_ID[active_section_id]
        active_group = sec.group_id

        # Строка 1: логотип + 4 группы + общие предупреждения
        row1 = Text()
        row1.append(ASCII_LOGO_COMPACT + " ", style="bold #fabd2f")

        group_badge_map = {
            "daily": (self._badges.get("open_habits", 0) + self._badges.get("anki_ready", 0)),
            "analysis": (self._badges.get("active_skips", 0) + self._badges.get("stop_signals", 0)),
        }

        for grp in GROUPS:
            label = grp.short_label if compact else grp.label
            bcount = group_badge_map.get(grp.id, 0)
            suffix = f"({bcount})" if bcount else ""
            if grp.id == active_group:
                row1.append(f" [{grp.fkey}] {label}{suffix} ", style="bold #1d2021 on #d79921")
            else:
                row1.append(f" {grp.fkey}:{label}{suffix} ", style="#a89984")

        if self._badges.get("stop_signals", 0):
            warn_sym = "!" if self.ascii_mode else "▲"
            row1.append(f" {warn_sym}STOP:{self._badges['stop_signals']}", style="bold #fb4934")

        # Строка 2: разделы текущей группы (переключение цифрами 1..6 или Tab)
        row2 = Text()
        group_secs = sections_in_group(active_group)
        sep = " | " if self.ascii_mode else " │ "
        for idx, item in enumerate(group_secs, start=1):
            if idx > 1:
                row2.append(sep, style="#504945")
            title = item.short_title if compact else item.title
            bval = self._badges.get(item.badge_key, 0) if item.badge_key else 0
            badge_str = f"[{bval}]" if bval else ""
            if item.id == active_section_id:
                row2.append(f"{idx}:{title}{badge_str}", style="bold #fabd2f underline")
            else:
                row2.append(f"{idx}:{title}{badge_str}", style="#a89984")

        row2.append("   [g:Все 17] [?:Справка]", style="#689d6a")

        self.query_one("#top-groups-row", Static).update(row1)
        self.query_one("#top-sections-row", Static).update(row2)
