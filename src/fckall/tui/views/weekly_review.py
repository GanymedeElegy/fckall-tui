# -*- coding: utf-8 -*-
"""Экран 9: Недельный обзор (метрики недели, причины пропусков, правка среды, история)."""

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, DataTable, Static

from fckall.services import analysis as analysis_service
from fckall.services.constants import SKIP_CORRECTIONS
from fckall.services.errors import ServiceError
from fckall.tui.modals.forms import FieldSpec, FormModal
from fckall.tui.views.base import BaseSectionView


class WeeklyReviewView(BaseSectionView):
    SECTION_ID = "weekly_review"
    FOOTER_HINTS = [
        ("e", "Записать правку"),
        ("[/]", "Неделя"),
    ]

    def __init__(self):
        super().__init__()
        self._week: str | None = None
        self._state: dict = {}

    def compose(self) -> ComposeResult:
        yield Static("", id="wr-header", classes="section-header")
        with Horizontal(classes="toolbar"):
            yield Button("« Пред. неделя [", id="wr-prev")
            yield Button("След. неделя » ]", id="wr-next")
            yield Button("Записать правку среды [e]", id="wr-edit", classes="primary-btn")
        yield Static("", id="wr-metrics", classes="panel-box")
        yield Static("", id="wr-reasons", classes="panel-box")
        yield Static("", id="wr-correction", classes="panel-box")
        yield Static("История прошлых обзоров:", classes="panel-box-title")
        yield DataTable(id="wr-history-table", cursor_type="row")

    def on_mount(self) -> None:
        table = self.query_one("#wr-history-table", DataTable)
        table.add_columns("Неделя", "Правка среды")
        self.refresh_data()

    def refresh_data(self) -> None:
        state = analysis_service.get_weekly_review(self._week)
        self._state = state
        self._week = state["week_start"]
        sym = self.sym

        self.query_one("#wr-header", Static).update(
            f"НЕДЕЛЬНЫЙ ОБЗОР  {sym.sep}  {state['week_range']}"
        )

        pct = f"{state['week_pct']}%" if state["week_pct"] is not None else "—"
        delta = f" ({state['week_delta']:+g}%)" if state["week_delta"] is not None else ""
        max_miss = str(state["max_miss"]) if state["max_miss"] is not None else "—"
        avg_ret = f"{state['avg_return']} ч" if state["avg_return"] is not None else "—"

        goal_lines = []
        for g in state["goal_totals"]:
            if g["total"]:
                gp = round(100 * g["done"] / g["total"])
                goal_lines.append(f"{g['name']}: {g['done']}/{g['total']} ({gp}%)")
        trends = ", ".join(
            f"{t['label']}: {t['change']} {t['unit']}" if t["change"] is not None else f"{t['label']}: —"
            for t in state["trends"]
        )
        metrics_text = (
            f"Выполнение: {pct}{delta}  {sym.sep}  Макс. пропусков подряд: {max_miss}  "
            f"{sym.sep}  Ср. возврат: {avg_ret} (ожидают: {state['pending']})\n"
            f"Восстановление: {trends}"
        )
        if goal_lines:
            metrics_text += "\nПо целям: " + " | ".join(goal_lines)
        self.query_one("#wr-metrics", Static).update(metrics_text)

        # Причины пропусков и рекомендованные правки
        if state["reasons"]:
            rlines = ["Причины пропусков и рекомендуемая правка среды:"]
            for r in state["reasons"]:
                hint = SKIP_CORRECTIONS.get(r["reason"], "Проанализировать препятствие")
                rlines.append(f"  {sym.bullet} {r['reason']} ({r['count']}×) {sym.arrow} {hint}")
            self.query_one("#wr-reasons", Static).update("\n".join(rlines))
        else:
            self.query_one("#wr-reasons", Static).update("За выбранную неделю пропусков с причинами нет.")

        rev = state["review"]
        cur_corr = rev["correction"] if rev and rev["correction"] else "(правка недели ещё не записана — нажмите [e])"
        self.query_one("#wr-correction", Static).update(f"1 правка среды на неделю:\n{cur_corr}")

        table = self.query_one("#wr-history-table", DataTable)
        table.clear()
        for h in state["history"]:
            table.add_row(h["week_start"], h["correction"] or "—")

    def _edit_correction(self) -> None:
        rev = self._state.get("review")
        cur = rev["correction"] if rev else ""
        fields = [
            FieldSpec(
                "correction",
                "Одна конкретная правка среды на неделю",
                value=cur,
                placeholder="Например: перенести слот английского на 08:30",
            )
        ]

        def _on_submit(data: dict | None) -> None:
            if not data:
                return
            try:
                analysis_service.save_weekly_review(self._week, str(data["correction"]))
            except ServiceError as exc:
                self.notify_err(str(exc))
                return
            self.notify_ok("Недельный обзор сохранён.")
            self.refresh_data()

        self.app.push_screen(
            FormModal(f"Недельный обзор ({self._state.get('week_range', '')})", fields, "Сохранить"),
            _on_submit,
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "wr-prev":
            self._week = self._state.get("prev_week")
            self.refresh_data()
        elif bid == "wr-next":
            self._week = self._state.get("next_week")
            self.refresh_data()
        elif bid == "wr-edit":
            self._edit_correction()

    def handle_view_key(self, key: str) -> bool:
        if key == "e":
            self._edit_correction()
            return True
        if key == "left_square_bracket":
            self._week = self._state.get("prev_week")
            self.refresh_data()
            return True
        if key == "right_square_bracket":
            self._week = self._state.get("next_week")
            self.refresh_data()
            return True
        return False
