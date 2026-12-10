# -*- coding: utf-8 -*-
"""Модальный диалог отметки привычки ✔/✘ с обязательной причиной при пропуске."""

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Select, Static

from fckall.services.constants import SKIP_REASONS


class MarkHabitModal(ModalScreen[dict[str, object] | None]):
    """Возвращает {"mark": 0|1, "reason": str} или None при отмене."""

    BINDINGS = [
        Binding("escape", "cancel", "Отмена"),
    ]

    def __init__(self, habit_name: str, date_str: str, default_mark: int = 0, current_reason: str = ""):
        super().__init__()
        self.habit_name = habit_name
        self.date_str = date_str
        self.default_mark = default_mark
        self.current_reason = current_reason

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-card"):
            yield Static(f"Отметка: {self.habit_name} ({self.date_str})", classes="modal-title")
            yield Label("Выберите причину пропуска (обязательно для ✘):")
            opts = [(r, r) for r in SKIP_REASONS] + [("Своя причина...", "__custom__")]
            initial = self.current_reason if self.current_reason in SKIP_REASONS else SKIP_REASONS[0]
            yield Select(opts, value=initial, allow_blank=False, id="mark-reason-select")
            yield Label("Или уточните причину вручную:")
            yield Input(
                value=self.current_reason if self.current_reason not in SKIP_REASONS else "",
                placeholder="Например: задержался на работе",
                id="mark-reason-custom",
            )
            with Horizontal(classes="modal-actions"):
                yield Button("Отмена [Esc]", id="mark-cancel")
                yield Button("Выполнено ✔", id="mark-done", classes="primary-btn")
                yield Button("Пропуск ✘", id="mark-miss", classes="danger-btn")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "mark-cancel":
            self.dismiss(None)
        elif event.button.id == "mark-done":
            self.dismiss({"mark": 1, "reason": ""})
        elif event.button.id == "mark-miss":
            custom = self.query_one("#mark-reason-custom", Input).value.strip()
            sel = str(self.query_one("#mark-reason-select", Select).value)
            reason = custom if custom else ("" if sel == "__custom__" else sel)
            if not reason:
                self.app.notify("При пропуске ✘ необходимо указать причину.", severity="error")
                return
            self.dismiss({"mark": 0, "reason": reason})

    def action_cancel(self) -> None:
        self.dismiss(None)
