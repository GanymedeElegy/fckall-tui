# -*- coding: utf-8 -*-
"""Экран 12: Энерго-аудит (замеры утро/день/вечер 1–5, ASCII-гистограмма пиков, журнал)."""

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, DataTable, Static

from fckall.core import models
from fckall.services import analysis as analysis_service
from fckall.services.constants import PERIOD_LABELS
from fckall.services.errors import ServiceError
from fckall.tui.modals.forms import FieldSpec, FormModal
from fckall.tui.views.base import BaseSectionView
from fckall.tui.widgets.charts import horizontal_bar


class EnergyView(BaseSectionView):
    SECTION_ID = "energy"
    FOOTER_HINTS = [
        ("a", "Добавить замер"),
    ]

    def __init__(self):
        super().__init__()
        self._state: dict = {}

    def compose(self) -> ComposeResult:
        yield Static("ЭНЕРГО-АУДИТ (УТРО / ДЕНЬ / ВЕЧЕР)", classes="section-header")
        with Horizontal(classes="toolbar"):
            yield Button("+ Замер энергии [a]", id="en-add", classes="primary-btn")
        yield Static("", id="en-chart", classes="panel-box")
        yield DataTable(id="en-table", cursor_type="row")

    def on_mount(self) -> None:
        table = self.query_one("#en-table", DataTable)
        table.add_columns("Дата", "Период", "Энергия (1-5)")
        self.refresh_data()

    def refresh_data(self) -> None:
        state = analysis_service.get_energy_audit()
        self._state = state
        sym = self.sym

        analysis = state["analysis"]
        best = set(state["best_periods"])
        if analysis:
            lines = [f"Окно 7-дневного аудита: {state['audit_range']} (замеров: {state['audit_count']})"]
            for row in analysis:
                p = row["period"]
                lbl = PERIOD_LABELS.get(p, p).ljust(7)
                val = float(row["avg_energy"])
                bar = horizontal_bar(val, 5.0, 20, sym)
                peak = f" {sym.ok} ПИК" if p in best else ""
                lines.append(f"  {lbl} [{bar}] {val:.2f}/5 (n={row['n']}){peak}")
            self.query_one("#en-chart", Static).update("\n".join(lines))
        else:
            self.query_one("#en-chart", Static).update(
                "Замеров энергии пока нет. Нажмите [a], чтобы зафиксировать оценки (1–5) за утро/день/вечер."
            )

        table = self.query_one("#en-table", DataTable)
        table.clear()
        for h in state["history"]:
            table.add_row(
                h["date"],
                PERIOD_LABELS.get(h["period"], h["period"]),
                f"{h['energy']} / 5",
            )

    def _add_energy(self) -> None:
        entries = self._state.get("entries", {})
        fields = [
            FieldSpec("date", "Дата (ГГГГ-ММ-ДД)", value=models.today_str()),
            FieldSpec("morning", "Утро (1–5, можно пусто)", value=str(entries["morning"]["energy"]) if "morning" in entries else ""),
            FieldSpec("day", "День (1–5, можно пусто)", value=str(entries["day"]["energy"]) if "day" in entries else ""),
            FieldSpec("evening", "Вечер (1–5, можно пусто)", value=str(entries["evening"]["energy"]) if "evening" in entries else ""),
        ]

        def _on_submit(data: dict | None) -> None:
            if not data:
                return
            try:
                analysis_service.save_energy_audit(
                    date_str=str(data["date"]),
                    morning=data["morning"],
                    day=data["day"],
                    evening=data["evening"],
                )
            except ServiceError as exc:
                self.notify_err(str(exc))
                return
            self.notify_ok("Оценки энергии сохранены.")
            self.refresh_data()

        self.app.push_screen(FormModal("Замер энергии (1–5)", fields, "Сохранить"), _on_submit)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "en-add":
            self._add_energy()

    def handle_view_key(self, key: str) -> bool:
        if key == "a":
            self._add_energy()
            return True
        return False
