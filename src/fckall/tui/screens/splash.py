# -*- coding: utf-8 -*-
"""Пропускаемый экран приветствия с фирменным ASCII-логотипом F#CK ALL."""

from textual import events
from textual.app import ComposeResult
from textual.containers import Center, Vertical
from textual.screen import ModalScreen
from textual.widgets import Static

from fckall.tui.theme import ASCII_LOGO


class SplashScreen(ModalScreen[None]):
    """Компактная ретро-заставка; мгновенно закрывается любой клавишей или кликом."""

    def __init__(self, db_path: str):
        super().__init__()
        self.db_path = db_path

    def compose(self) -> ComposeResult:
        with Vertical(id="splash-box"):
            with Center(id="splash-logo-wrap"):
                yield Static(ASCII_LOGO, id="splash-logo", markup=False)
            yield Static(
                "СУПЕР-ДИСЦИПЛИНА  •  ТЕРМИНАЛЬНЫЙ ЖУРНАЛ (OFFLINE SQLITE WAL)",
                id="splash-sub",
            )
            yield Static(f"БД: {self.db_path}", id="splash-db")
            yield Static("Нажмите любую клавишу для входа...", id="splash-hint")

    def on_key(self, event: events.Key) -> None:
        event.stop()
        self.dismiss(None)

    def on_click(self, event: events.Click) -> None:
        event.stop()
        self.dismiss(None)
