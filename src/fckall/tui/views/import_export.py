# -*- coding: utf-8 -*-
"""Экран 16: Импорт / экспорт (.xlsx, шаблон .xlsx, согласованный бэкап .db через Backup API)."""

import os

from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, Static

from fckall.core import models
from fckall.services import data as data_service
from fckall.services.errors import ServiceError
from fckall.tui.modals.file_picker import FilePickerModal
from fckall.tui.views.base import BaseSectionView


class ImportExportView(BaseSectionView):
    SECTION_ID = "import_export"
    FOOTER_HINTS = [
        ("x", "Экспорт .xlsx"),
        ("t", "Шаблон .xlsx"),
        ("i", "Импорт .xlsx"),
        ("b", "Бэкап .db"),
    ]

    def compose(self) -> ComposeResult:
        yield Static("ИМПОРТ / ЭКСПОРТ И РЕЗЕРВНОЕ КОПИРОВАНИЕ", classes="section-header")
        with Horizontal(classes="toolbar"):
            yield Button("Экспорт .xlsx [x]", id="ie-export", classes="primary-btn")
            yield Button("Шаблон .xlsx [t]", id="ie-template")
            yield Button("Импорт .xlsx [i]", id="ie-import")
            yield Button("Бэкап SQLite .db [b]", id="ie-backup", classes="primary-btn")
        yield Static("", id="ie-info", classes="panel-box")
        yield Static("", id="ie-log", classes="panel-box")

    def on_mount(self) -> None:
        self.refresh_data()

    def refresh_data(self) -> None:
        wal = models.check_wal_status()
        sync_lbl = "FULL" if wal["synchronous"] == 2 else str(wal["synchronous"])
        self.query_one("#ie-info", Static).update(
            f"Текущая база: {wal['db_path']}\n"
            f"Режим SQLite: journal_mode={wal['journal_mode'].upper()}, "
            f"synchronous={sync_lbl}, busy_timeout={wal['busy_timeout']}ms\n\n"
            f"• Бэкап .db выполняется строго через SQLite Online Backup API (согласованный снимок WAL).\n"
            f"• Экспорт .xlsx не включает секретную ссылку и кэш Google Calendar.\n"
            f"• Импорт .xlsx выполняется атомарно: при ошибке в любой строке все изменения откатываются."
        )

    def _set_log(self, msg: str) -> None:
        self.query_one("#ie-log", Static).update(msg)

    def _ask_export(self) -> None:
        default = os.path.join(os.getcwd(), f"super-disciplina-{models.today_str()}.xlsx")

        def _on_pick(path: str | None) -> None:
            if path:
                self._export_worker(path)

        self.app.push_screen(FilePickerModal("Сохранить экспорт Excel (.xlsx)", default, mode="save"), _on_pick)

    @work(thread=True)
    def _export_worker(self, path: str) -> None:
        try:
            saved = data_service.export_excel_file(path)
            self.app.call_from_thread(self._finish_op, True, f"Экспорт .xlsx сохранён: {saved}")
        except (OSError, ServiceError) as exc:
            self.app.call_from_thread(self._finish_op, False, f"Ошибка экспорта: {exc}")

    def _ask_template(self) -> None:
        default = os.path.join(os.getcwd(), "shablon-import.xlsx")

        def _on_pick(path: str | None) -> None:
            if path:
                self._template_worker(path)

        self.app.push_screen(FilePickerModal("Сохранить шаблон Excel (.xlsx)", default, mode="save"), _on_pick)

    @work(thread=True)
    def _template_worker(self, path: str) -> None:
        try:
            saved = data_service.template_excel_file(path)
            self.app.call_from_thread(self._finish_op, True, f"Шаблон .xlsx сохранён: {saved}")
        except (OSError, ServiceError) as exc:
            self.app.call_from_thread(self._finish_op, False, f"Ошибка создания шаблона: {exc}")

    def _ask_import(self) -> None:
        def _on_pick(path: str | None) -> None:
            if path:
                self._import_worker(path)

        self.app.push_screen(FilePickerModal("Открыть файл Excel (.xlsx) для импорта", mode="open"), _on_pick)

    @work(thread=True)
    def _import_worker(self, path: str) -> None:
        try:
            counts = data_service.import_excel_file(path)
            summary = "; ".join(f"{k}: {v}" for k, v in counts.items())
            self.app.call_from_thread(self._finish_op, True, f"Импорт .xlsx завершён. {summary}")
        except (OSError, ServiceError) as exc:
            self.app.call_from_thread(self._finish_op, False, str(exc))

    def _ask_backup(self) -> None:
        default = os.path.join(os.getcwd(), f"super-disciplina-{models.today_str()}.db")

        def _on_pick(path: str | None) -> None:
            if path:
                self._backup_worker(path)

        self.app.push_screen(FilePickerModal("Сохранить резервную копию SQLite (.db)", default, mode="save"), _on_pick)

    @work(thread=True)
    def _backup_worker(self, path: str) -> None:
        try:
            saved = data_service.create_db_backup(path)
            self.app.call_from_thread(self._finish_op, True, f"Согласованная копия БД сохранена: {saved}")
        except (OSError, ServiceError) as exc:
            self.app.call_from_thread(self._finish_op, False, f"Ошибка бэкапа: {exc}")

    def _finish_op(self, ok: bool, msg: str) -> None:
        self._set_log(msg)
        if ok:
            self.notify_ok(msg)
            self.sync_app_chrome()
        else:
            self.notify_err(msg)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "ie-export":
            self._ask_export()
        elif bid == "ie-template":
            self._ask_template()
        elif bid == "ie-import":
            self._ask_import()
        elif bid == "ie-backup":
            self._ask_backup()

    def handle_view_key(self, key: str) -> bool:
        if key == "x":
            self._ask_export()
            return True
        if key == "t":
            self._ask_template()
            return True
        if key == "i":
            self._ask_import()
            return True
        if key == "b":
            self._ask_backup()
            return True
        return False
