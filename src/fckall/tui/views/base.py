# -*- coding: utf-8 -*-
"""Базовый класс представления раздела TUI."""

from textual.containers import VerticalScroll

from fckall.tui.symbols import Symbols


class BaseSectionView(VerticalScroll):
    """Базовый прокручиваемый контейнер для любого из 17 разделов."""

    SECTION_ID: str = ""
    FOOTER_HINTS: list[tuple[str, str]] = []

    @property
    def sym(self) -> Symbols:
        return self.app.symbols  # type: ignore[attr-defined]

    def on_mount(self) -> None:
        self.call_after_refresh(self.refresh_data)

    def refresh_data(self) -> None:
        """Перечитывает данные из services/* и обновляет виджеты."""

    def handle_view_key(self, key: str) -> bool:
        """Обработка контекстной горячей клавиши. Возвращает True если обработано."""
        return False

    def notify_ok(self, message: str) -> None:
        self.app.notify(message, severity="information")

    def notify_err(self, message: str) -> None:
        self.app.notify(message, severity="error")

    def sync_app_chrome(self) -> None:
        """Обновляет бейджи шапки и футер после изменения данных."""
        if hasattr(self.app, "refresh_chrome"):
            self.app.refresh_chrome()  # type: ignore[attr-defined]
