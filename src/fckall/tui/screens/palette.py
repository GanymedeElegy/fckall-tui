# -*- coding: utf-8 -*-
"""Модальная палитра всех 17 разделов (вызов по клавише `g`)."""

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, OptionList, Static
from textual.widgets.option_list import Option

from fckall.tui.navigation import GROUP_BY_ID, SECTIONS


class SectionPaletteScreen(ModalScreen[str | None]):
    """Быстрый переход к любому из 17 разделов с фильтрацией."""

    BINDINGS = [
        Binding("escape", "cancel", "Закрыть"),
        Binding("down", "move_down", "Вниз", show=False),
        Binding("up", "move_up", "Вверх", show=False),
    ]

    def __init__(self, current_section_id: str):
        super().__init__()
        self.current_section_id = current_section_id
        self._filtered_ids: list[str] = []

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-card"):
            yield Static("Палитра разделов (17 разделов) — введите фильтр или выберите Enter", classes="modal-title")
            yield Input(placeholder="Поиск раздела (например: anki, цели, обзор, бэкап)...", id="palette-filter")
            yield OptionList(id="palette-list")
            yield Static("[Enter] Перейти  |  [↑/↓] Выбор  |  [Esc] Отмена", classes="muted")

    def on_mount(self) -> None:
        self._populate("")
        self.query_one("#palette-filter", Input).focus()

    def _populate(self, query: str) -> None:
        q = query.strip().lower()
        opt_list = self.query_one("#palette-list", OptionList)
        opt_list.clear_options()
        self._filtered_ids = []
        selected_idx = 0
        for sec in SECTIONS:
            grp = GROUP_BY_ID[sec.group_id]
            haystack = f"{sec.id} {sec.title} {grp.label} {sec.description}".lower()
            if q and q not in haystack:
                continue
            marker = "*" if sec.id == self.current_section_id else " "
            label = f"{marker} [{grp.label}] {sec.title} — {sec.description}"
            opt_list.add_option(Option(label, id=sec.id))
            if sec.id == self.current_section_id:
                selected_idx = len(self._filtered_ids)
            self._filtered_ids.append(sec.id)
        if self._filtered_ids:
            opt_list.highlighted = selected_idx

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "palette-filter":
            self._populate(event.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "palette-filter":
            self._select_highlighted()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_id:
            self.dismiss(str(event.option_id))

    def _select_highlighted(self) -> None:
        opt_list = self.query_one("#palette-list", OptionList)
        idx = opt_list.highlighted
        if idx is not None and 0 <= idx < len(self._filtered_ids):
            self.dismiss(self._filtered_ids[idx])
        elif self._filtered_ids:
            self.dismiss(self._filtered_ids[0])

    def action_move_down(self) -> None:
        opt_list = self.query_one("#palette-list", OptionList)
        opt_list.action_cursor_down()

    def action_move_up(self) -> None:
        opt_list = self.query_one("#palette-list", OptionList)
        opt_list.action_cursor_up()

    def action_cancel(self) -> None:
        self.dismiss(None)
