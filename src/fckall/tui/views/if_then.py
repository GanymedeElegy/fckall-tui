# -*- coding: utf-8 -*-
"""Экран 6: Планы «если — то» (с привязкой к привычке, добавление и удаление)."""

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, DataTable, Static

from fckall.services import planning as planning_service
from fckall.services.errors import ServiceError
from fckall.tui.modals.confirm import ConfirmModal
from fckall.tui.modals.forms import FieldSpec, FormModal
from fckall.tui.views.base import BaseSectionView


class IfThenView(BaseSectionView):
    SECTION_ID = "if_then"
    FOOTER_HINTS = [
        ("a", "Добавить план"),
        ("d", "Удалить"),
    ]

    def __init__(self):
        super().__init__()
        self._plans: list = []
        self._habits: list = []

    def compose(self) -> ComposeResult:
        yield Static("ПЛАНЫ «ЕСЛИ — ТО»", classes="section-header")
        with Horizontal(classes="toolbar"):
            yield Button("+ План [a]", id="it-add", classes="primary-btn")
            yield Button("Удалить [d]", id="it-del", classes="danger-btn")
        yield DataTable(id="ifthen-table", cursor_type="row")
        yield Static("", id="ifthen-hint", classes="muted")

    def on_mount(self) -> None:
        table = self.query_one("#ifthen-table", DataTable)
        table.add_columns("Если (условие)", "То (действие)", "Привычка")
        self.refresh_data()

    def refresh_data(self) -> None:
        state = planning_service.get_if_then_state()
        self._plans = list(state["plans"])
        self._habits = list(state["habits"])
        table = self.query_one("#ifthen-table", DataTable)
        prev = table.cursor_row
        table.clear()
        for p in self._plans:
            table.add_row(p["condition"], p["action"], p["habit_name"] or "—")
        if self._plans:
            table.move_cursor(row=min(prev, len(self._plans) - 1))
        hint = self.query_one("#ifthen-hint", Static)
        hint.update(
            f"Всего планов: {len(self._plans)}"
            if self._plans
            else "Планов пока нет. Нажмите [a], чтобы задать реакцию на препятствие."
        )

    def _add_plan(self) -> None:
        opts = [("— Без привычки —", "")] + [(h["name"], str(h["id"])) for h in self._habits]
        fields = [
            FieldSpec("condition", "Если (препятствие / ситуация) *", placeholder="Если устал после работы"),
            FieldSpec("action", "То (конкретное действие) *", placeholder="То делаю минимум 10 минут"),
            FieldSpec("habit_id", "Привычка", kind="select", value="", options=opts),
        ]

        def _on_submit(data: dict | None) -> None:
            if not data:
                return
            try:
                planning_service.create_if_then_plan(
                    str(data["condition"]), str(data["action"]), data["habit_id"] or None
                )
            except ServiceError as exc:
                self.notify_err(str(exc))
                return
            self.notify_ok("План «если — то» добавлен.")
            self.refresh_data()

        self.app.push_screen(FormModal("Новый план «если — то»", fields, "Добавить"), _on_submit)

    def _delete_plan(self) -> None:
        if not self._plans:
            return
        table = self.query_one("#ifthen-table", DataTable)
        if not (0 <= table.cursor_row < len(self._plans)):
            return
        plan = self._plans[table.cursor_row]

        def _on_confirm(ok: bool) -> None:
            if not ok:
                return
            planning_service.delete_if_then_plan(plan["id"])
            self.notify_ok("План удалён.")
            self.refresh_data()

        self.app.push_screen(
            ConfirmModal("Удалить план", f"Удалить «{plan['condition']} → {plan['action']}»?"),
            _on_confirm,
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "it-add":
            self._add_plan()
        elif event.button.id == "it-del":
            self._delete_plan()

    def handle_view_key(self, key: str) -> bool:
        if key == "a":
            self._add_plan()
            return True
        if key == "d":
            self._delete_plan()
            return True
        return False
