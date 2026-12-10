# -*- coding: utf-8 -*-
"""Экран 14: Отчёт без оценки (быстрая фиксация ✔/✘ за дату, адресат, история 14 дней)."""

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, DataTable, Static

from fckall.core import models
from fckall.services import analysis as analysis_service
from fckall.services.errors import ServiceError
from fckall.tui.modals.forms import FieldSpec, FormModal
from fckall.tui.views.base import BaseSectionView


class ReportView(BaseSectionView):
    SECTION_ID = "report"
    FOOTER_HINTS = [
        ("y", "✔ Сегодня"),
        ("n", "✘ Сегодня"),
        ("a", "За дату / Адресат"),
    ]

    def __init__(self):
        super().__init__()
        self._recipient = ""

    def compose(self) -> ComposeResult:
        yield Static("ОТЧЁТ БЕЗ ОЦЕНКИ (ТОЛЬКО ФАКТ ✔ / ✘)", classes="section-header")
        with Horizontal(classes="toolbar"):
            yield Button("✔ Зафиксировать сегодня [y]", id="rep-ok", classes="primary-btn")
            yield Button("✘ Пропуск сегодня [n]", id="rep-miss", classes="danger-btn")
            yield Button("За дату / Адресат [a]", id="rep-form")
        yield Static("", id="rep-info", classes="panel-box")
        yield DataTable(id="rep-table", cursor_type="row")

    def on_mount(self) -> None:
        table = self.query_one("#rep-table", DataTable)
        table.add_columns("Дата", "Факт", "Адресат", "Время фиксации")
        self.refresh_data()

    def refresh_data(self) -> None:
        state = analysis_service.get_reports(limit=14)
        self._recipient = state["recipient"] or ""
        sym = self.sym

        self.query_one("#rep-info", Static).update(
            f"Текущий адресат отчёта: {self._recipient or '(не задан — нажмите [a])'}\n"
            f"Правило методички: только сухой факт {sym.ok} или {sym.miss}, без оправданий и оценок."
        )

        table = self.query_one("#rep-table", DataTable)
        table.clear()
        for r in state["reports"]:
            table.add_row(
                r["date"],
                sym.ok if r["mark"] else sym.miss,
                r["recipient"] or "—",
                r["sent_at"] or "—",
            )

    def _quick_submit(self, mark: int) -> None:
        try:
            analysis_service.submit_report(mark, models.today_str(), self._recipient)
        except ServiceError as exc:
            self.notify_err(str(exc))
            return
        self.notify_ok(f"Отчёт за сегодня зафиксирован: {self.sym.ok if mark else self.sym.miss}")
        self.refresh_data()

    def _open_form(self) -> None:
        fields = [
            FieldSpec("date", "Дата (ГГГГ-ММ-ДД)", value=models.today_str()),
            FieldSpec(
                "mark",
                "Факт дня",
                kind="select",
                value="1",
                options=[("✔ Выполнено", "1"), ("✘ Не выполнено", "0")],
            ),
            FieldSpec("recipient", "Адресат отчёта", value=self._recipient, placeholder="Имя или контакт"),
        ]

        def _on_submit(data: dict | None) -> None:
            if not data:
                return
            try:
                analysis_service.submit_report(
                    mark=str(data["mark"]),
                    date_str=str(data["date"]),
                    recipient=str(data["recipient"]),
                )
            except ServiceError as exc:
                self.notify_err(str(exc))
                return
            self.notify_ok("Отчёт сохранён.")
            self.refresh_data()

        self.app.push_screen(FormModal("Отчёт без оценки", fields, "Зафиксировать"), _on_submit)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "rep-ok":
            self._quick_submit(1)
        elif bid == "rep-miss":
            self._quick_submit(0)
        elif bid == "rep-form":
            self._open_form()

    def handle_view_key(self, key: str) -> bool:
        if key == "y":
            self._quick_submit(1)
            return True
        if key == "n":
            self._quick_submit(0)
            return True
        if key == "a":
            self._open_form()
            return True
        return False
