# -*- coding: utf-8 -*-
"""Модальный выбор/сохранение файла в терминале (.xlsx, .apkg, .db)."""

import os

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, DirectoryTree, Input, Label, Static


class FilePickerModal(ModalScreen[str | None]):
    """Позволяет выбрать файл через DirectoryTree или ввести путь напрямую (поддержка `~`)."""

    BINDINGS = [
        Binding("escape", "cancel", "Отмена"),
    ]

    def __init__(
        self,
        title: str,
        default_path: str = "",
        mode: str = "open",  # "open" | "save"
        start_dir: str | None = None,
    ):
        super().__init__()
        self.title_text = title
        self.mode = mode
        self.start_dir = os.path.abspath(start_dir or os.getcwd())
        self.default_path = default_path or self.start_dir

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-card"):
            yield Static(self.title_text, classes="modal-title")
            yield Label("Путь к файлу (можно использовать ~):")
            yield Input(value=self.default_path, id="fp-path")
            yield DirectoryTree(self.start_dir, id="fp-tree")
            with Horizontal(classes="modal-actions"):
                yield Button("Отмена [Esc]", id="fp-cancel")
                btn_label = "Сохранить [Enter]" if self.mode == "save" else "Открыть [Enter]"
                yield Button(btn_label, id="fp-ok", classes="primary-btn")

    def on_mount(self) -> None:
        self.query_one("#fp-path", Input).focus()

    def on_directory_tree_file_selected(self, event: DirectoryTree.FileSelected) -> None:
        self.query_one("#fp-path", Input).value = str(event.path)

    def on_directory_tree_directory_selected(self, event: DirectoryTree.DirectorySelected) -> None:
        if self.mode == "save":
            current = self.query_one("#fp-path", Input).value.strip()
            basename = os.path.basename(current) if current and not os.path.isdir(current) else "export.dat"
            self.query_one("#fp-path", Input).value = os.path.join(str(event.path), basename)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "fp-path":
            self._submit()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "fp-ok":
            self._submit()
        else:
            self.dismiss(None)

    def _submit(self) -> None:
        val = self.query_one("#fp-path", Input).value.strip()
        if not val:
            self.app.notify("Укажите путь к файлу.", severity="error")
            return
        self.dismiss(val)

    def action_cancel(self) -> None:
        self.dismiss(None)
