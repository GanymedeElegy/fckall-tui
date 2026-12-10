# -*- coding: utf-8 -*-
"""Экран 11: Восстановление (стоп-сигналы, маркеры сна/пульса/самочувствия, ASCII/Unicode графики)."""

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, DataTable, Static

from fckall.core import models
from fckall.services import analysis as analysis_service
from fckall.services.errors import ServiceError
from fckall.tui.modals.confirm import ConfirmModal
from fckall.tui.modals.forms import FieldSpec, FormModal
from fckall.tui.views.base import BaseSectionView
from fckall.tui.widgets.charts import sparkline


class MarkersView(BaseSectionView):
    SECTION_ID = "markers"
    FOOTER_HINTS = [
        ("a", "Записать маркеры"),
        ("d", "Удалить"),
    ]

    def __init__(self):
        super().__init__()
        self._markers: list = []

    def compose(self) -> ComposeResult:
        yield Static("МАРКЕРЫ ВОССТАНОВЛЕНИЯ", classes="section-header")
        with Horizontal(classes="toolbar"):
            yield Button("+ Запись за день [a]", id="mk-add", classes="primary-btn")
            yield Button("Удалить [d]", id="mk-del", classes="danger-btn")
        yield Static("", id="mk-signals", classes="panel-box")
        yield Static("", id="mk-charts", classes="panel-box")
        yield DataTable(id="mk-table", cursor_type="row")

    def on_mount(self) -> None:
        table = self.query_one("#mk-table", DataTable)
        table.add_columns("Дата", "Сон (ч)", "Пульс покоя", "Самочувствие (1-5)")
        self.refresh_data()

    def refresh_data(self) -> None:
        state = analysis_service.get_markers(limit=30)
        self._markers = list(state["markers"])
        chart = state["chart"]
        signals = state["signals"]
        sym = self.sym

        sig_box = self.query_one("#mk-signals", Static)
        if signals:
            sig_box.update(f"{sym.warn} СТОП-СИГНАЛЫ:\n" + "\n".join(f"  {sym.bullet} {s}" for s in signals))
            sig_box.styles.display = "block"
        else:
            sig_box.update(f"{sym.ok} Стоп-сигналов по сну и пульсу нет.")
            sig_box.styles.display = "block"

        sleep_vals = [m["sleep_hours"] for m in chart]
        pulse_vals = [m["resting_pulse"] for m in chart]
        well_vals = [m["wellbeing"] for m in chart]

        def _range_lbl(vals):
            clean = [v for v in vals if v is not None]
            return f"min {min(clean):g} / max {max(clean):g} / посл. {clean[-1]:g}" if clean else "нет данных"

        charts_text = (
            f"Динамика за последние {len(chart)} записей:\n"
            f"  Сон (ч):       {sparkline(sleep_vals, sym)}   ({_range_lbl(sleep_vals)})\n"
            f"  Пульс покоя:   {sparkline(pulse_vals, sym)}   ({_range_lbl(pulse_vals)})\n"
            f"  Самочувствие:  {sparkline(well_vals, sym)}   ({_range_lbl(well_vals)})"
        )
        self.query_one("#mk-charts", Static).update(charts_text)

        table = self.query_one("#mk-table", DataTable)
        prev = table.cursor_row
        table.clear()
        for m in self._markers:
            table.add_row(
                m["date"],
                str(m["sleep_hours"]) if m["sleep_hours"] is not None else "—",
                str(m["resting_pulse"]) if m["resting_pulse"] is not None else "—",
                str(m["wellbeing"]) if m["wellbeing"] is not None else "—",
            )
        if self._markers:
            table.move_cursor(row=min(prev, len(self._markers) - 1))

    def _add_marker(self) -> None:
        fields = [
            FieldSpec("date", "Дата (ГГГГ-ММ-ДД)", value=models.today_str()),
            FieldSpec("sleep_hours", "Сон (часы, например 7.5)", placeholder="7.5"),
            FieldSpec("resting_pulse", "Пульс покоя (уд/мин)", placeholder="58"),
            FieldSpec("wellbeing", "Самочувствие (1–5)", placeholder="4"),
        ]

        def _on_submit(data: dict | None) -> None:
            if not data:
                return
            try:
                analysis_service.save_marker(
                    date_str=str(data["date"]),
                    sleep_hours=data["sleep_hours"],
                    resting_pulse=data["resting_pulse"],
                    wellbeing=data["wellbeing"],
                )
            except ServiceError as exc:
                self.notify_err(str(exc))
                return
            self.notify_ok("Маркеры восстановления сохранены.")
            self.refresh_data()
            self.sync_app_chrome()

        self.app.push_screen(FormModal("Маркеры восстановления за день", fields, "Сохранить"), _on_submit)

    def _delete_marker(self) -> None:
        if not self._markers:
            return
        table = self.query_one("#mk-table", DataTable)
        if not (0 <= table.cursor_row < len(self._markers)):
            return
        m = self._markers[table.cursor_row]

        def _on_confirm(ok: bool) -> None:
            if not ok:
                return
            analysis_service.delete_marker(m["id"])
            self.notify_ok("Запись удалена.")
            self.refresh_data()
            self.sync_app_chrome()

        self.app.push_screen(ConfirmModal("Удалить запись", f"Удалить маркеры за {m['date']}?"), _on_confirm)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "mk-add":
            self._add_marker()
        elif event.button.id == "mk-del":
            self._delete_marker()

    def handle_view_key(self, key: str) -> bool:
        if key == "a":
            self._add_marker()
            return True
        if key == "d":
            self._delete_marker()
            return True
        return False
