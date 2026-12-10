# -*- coding: utf-8 -*-
"""Модальный диалог подтверждения опасного действия."""

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Static


class ConfirmModal(ModalScreen[bool]):
    """Возвращает True при подтверждении и False при отмене."""

    BINDINGS = [
        Binding("escape", "cancel", "Отмена"),
        Binding("y", "confirm", "Да"),
        Binding("n", "cancel", "Нет"),
    ]

    def __init__(self, title: str, message: str, confirm_label: str = "Удалить"):
        super().__init__()
        self.title_text = title
        self.message_text = message
        self.confirm_label = confirm_label

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-card"):
            yield Static(self.title_text, classes="modal-title")
            yield Static(self.message_text)
            with Horizontal(classes="modal-actions"):
                yield Button("Отмена [Esc]", id="confirm-no")
                yield Button(f"{self.confirm_label} [y]", id="confirm-yes", classes="danger-btn")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "confirm-yes")

    def action_confirm(self) -> None:
        self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)
