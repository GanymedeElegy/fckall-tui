# -*- coding: utf-8 -*-
"""Экран 17: Настройки (тема Gruvbox Dark/Light/Mono, напоминания, адресат, статус БД и WAL)."""

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, Static

from fckall.core import models
from fckall.services import settings as settings_service
from fckall.tui.modals.forms import FieldSpec, FormModal
from fckall.tui.views.base import BaseSectionView


class SettingsView(BaseSectionView):
    SECTION_ID = "settings"
    FOOTER_HINTS = [
        ("t", "Сменить тему"),
        ("e", "Редактировать"),
        ("c", "WAL checkpoint"),
    ]

    def __init__(self):
        super().__init__()
        self._settings: dict = {}

    def compose(self) -> ComposeResult:
        yield Static("НАСТРОЙКИ И ДИАГНОСТИКА БАЗЫ ДАННЫХ", classes="section-header")
        with Horizontal(classes="toolbar"):
            yield Button("Переключить тему [t]", id="st-theme", classes="primary-btn")
            yield Button("Редактировать [e]", id="st-edit")
            yield Button("WAL Checkpoint [c]", id="st-cp")
        yield Static("", id="st-main", classes="panel-box")
        yield Static("", id="st-db", classes="panel-box")

    def on_mount(self) -> None:
        self.refresh_data()

    def refresh_data(self) -> None:
        s = settings_service.get_settings()
        self._settings = s
        wal = models.check_wal_status()
        sync_lbl = "FULL (2)" if wal["synchronous"] == 2 else str(wal["synchronous"])
        no_color = getattr(self.app, "no_color", False)
        ascii_mode = getattr(self.app, "ascii_mode", False)

        theme_lbl = "Gruvbox Mono (--no-color)" if no_color else (
            "Gruvbox Light" if s["theme"] == "light" else "Gruvbox Dark"
        )
        self.query_one("#st-main", Static).update(
            f"Тема оформления:     {theme_lbl}  (в БД: {s['theme']})\n"
            f"Режим символов:      {'ASCII (--ascii)' if ascii_mode else 'Unicode'}\n"
            f"Утреннее напоминание:{s['morning_reminder'] or '—'}\n"
            f"Вечернее напоминание:{s['evening_reminder'] or '—'}\n"
            f"Адресат отчёта:      {s['report_recipient'] or '(не задан)'}"
        )

        self.query_one("#st-db", Static).update(
            f"БАЗА ДАННЫХ SQLite:\n"
            f"  Путь:          {wal['db_path']}\n"
            f"  journal_mode:  {wal['journal_mode'].upper()}\n"
            f"  synchronous:   {sync_lbl}\n"
            f"  busy_timeout:  {wal['busy_timeout']} ms\n"
            f"  foreign_keys:  {'ON' if wal['foreign_keys'] else 'OFF'}"
        )

    def _toggle_theme(self) -> None:
        new_theme = settings_service.toggle_theme()
        if hasattr(self.app, "apply_configured_theme"):
            self.app.apply_configured_theme()  # type: ignore[attr-defined]
        self.notify_ok(f"Тема переключена: {new_theme}")
        self.refresh_data()

    def _edit_settings(self) -> None:
        s = self._settings
        fields = [
            FieldSpec(
                "theme",
                "Тема (синхронизируется с веб-версией)",
                kind="select",
                value=s.get("theme", "dark"),
                options=[("Gruvbox Dark (dark)", "dark"), ("Gruvbox Light (light)", "light")],
            ),
            FieldSpec("morning_reminder", "Утреннее напоминание (ЧЧ:ММ)", value=s.get("morning_reminder", "07:00")),
            FieldSpec("evening_reminder", "Вечернее напоминание (ЧЧ:ММ)", value=s.get("evening_reminder", "21:00")),
            FieldSpec("report_recipient", "Адресат отчёта без оценки", value=s.get("report_recipient", "")),
        ]

        def _on_submit(data: dict | None) -> None:
            if not data:
                return
            settings_service.save_settings(
                theme=str(data["theme"]),
                morning_reminder=str(data["morning_reminder"]),
                evening_reminder=str(data["evening_reminder"]),
                report_recipient=str(data["report_recipient"]),
            )
            if hasattr(self.app, "apply_configured_theme"):
                self.app.apply_configured_theme()  # type: ignore[attr-defined]
            self.notify_ok("Настройки сохранены.")
            self.refresh_data()

        self.app.push_screen(FormModal("Настройки приложения", fields, "Сохранить"), _on_submit)

    def _run_checkpoint(self) -> None:
        cp = models.wal_checkpoint("PASSIVE")
        self.notify_ok(f"WAL checkpoint выполнен: log={cp['log']}, checkpointed={cp['checkpointed']}, busy={cp['busy']}")
        self.refresh_data()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "st-theme":
            self._toggle_theme()
        elif bid == "st-edit":
            self._edit_settings()
        elif bid == "st-cp":
            self._run_checkpoint()

    def handle_view_key(self, key: str) -> bool:
        if key == "t":
            self._toggle_theme()
            return True
        if key == "e":
            self._edit_settings()
            return True
        if key == "c":
            self._run_checkpoint()
            return True
        return False
