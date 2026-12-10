# -*- coding: utf-8 -*-
"""Динамическая нижняя строка горячих клавиш активного раздела."""

from rich.text import Text
from textual.widgets import Static


class FooterBar(Static):
    """Отображает контекстные горячие клавиши текущего экрана + базовые навигационные."""

    def __init__(self, ascii_mode: bool = False):
        super().__init__("", id="footer-bar")
        self.ascii_mode = ascii_mode

    def set_hints(self, view_hints: list[tuple[str, str]], status_msg: str = "") -> None:
        text = Text()
        sep = " | " if self.ascii_mode else " │ "
        all_hints = list(view_hints) + [
            ("F1-F4", "Группы"),
            ("g", "Разделы"),
            ("?", "Справка"),
            ("q", "Выход"),
        ]
        for idx, (key, label) in enumerate(all_hints):
            if idx > 0:
                text.append(sep, style="#504945")
            text.append(f"[{key}]", style="bold #fabd2f")
            text.append(f" {label}", style="#ebdbb2")
        if status_msg:
            text.append(f"  {status_msg}", style="bold #b8bb26")
        self.update(text)
