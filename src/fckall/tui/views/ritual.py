# -*- coding: utf-8 -*-
"""Экран 7: Стартовый ритуал (шаги по блокам, тип physical/mechanics, добавление/удаление)."""

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, DataTable, Static

from fckall.services import planning as planning_service
from fckall.services.errors import ServiceError
from fckall.tui.modals.confirm import ConfirmModal
from fckall.tui.modals.forms import FieldSpec, FormModal
from fckall.tui.views.base import BaseSectionView

STEP_TYPE_LABELS = {
    "physical": "Физический",
    "mechanics": "Механика",
}


class RitualView(BaseSectionView):
    SECTION_ID = "ritual"
    FOOTER_HINTS = [
        ("a", "Добавить шаг"),
        ("d", "Удалить шаг"),
    ]

    def __init__(self):
        super().__init__()
        self._steps: list = []

    def compose(self) -> ComposeResult:
        yield Static("СТАРТОВЫЙ РИТУАЛ", classes="section-header")
        with Horizontal(classes="toolbar"):
            yield Button("+ Шаг [a]", id="rit-add", classes="primary-btn")
            yield Button("Удалить [d]", id="rit-del", classes="danger-btn")
        yield DataTable(id="ritual-table", cursor_type="row")
        yield Static("", id="ritual-summary", classes="muted")

    def on_mount(self) -> None:
        table = self.query_one("#ritual-table", DataTable)
        table.add_columns("Блок", "#", "Тип", "Шаг")
        self.refresh_data()

    def refresh_data(self) -> None:
        state = planning_service.get_ritual_state()
        self._steps = list(state["steps"])
        table = self.query_one("#ritual-table", DataTable)
        prev = table.cursor_row
        table.clear()
        for s in self._steps:
            table.add_row(
                s["block"],
                str(s["step_order"]),
                STEP_TYPE_LABELS.get(s["step_type"], s["step_type"]),
                s["text"],
            )
        if self._steps:
            table.move_cursor(row=min(prev, len(self._steps) - 1))
        blocks_count = len(state["grouped"])
        self.query_one("#ritual-summary", Static).update(
            f"Блоков: {blocks_count} | Шагов: {len(self._steps)}"
        )

    def _add_step(self) -> None:
        fields = [
            FieldSpec("block", "Блок *", placeholder="Например: Утро / Работа / Тренировка"),
            FieldSpec(
                "step_type",
                "Тип шага",
                kind="select",
                value="physical",
                options=[("Физический (действие телом)", "physical"), ("Механика (подготовка среды)", "mechanics")],
            ),
            FieldSpec("text", "Текст шага *", placeholder="Убрать телефон в другую комнату"),
        ]

        def _on_submit(data: dict | None) -> None:
            if not data:
                return
            try:
                planning_service.create_ritual_step(
                    str(data["block"]), str(data["text"]), str(data["step_type"])
                )
            except ServiceError as exc:
                self.notify_err(str(exc))
                return
            self.notify_ok("Шаг ритуала добавлен.")
            self.refresh_data()

        self.app.push_screen(FormModal("Новый шаг стартового ритуала", fields, "Добавить"), _on_submit)

    def _delete_step(self) -> None:
        if not self._steps:
            return
        table = self.query_one("#ritual-table", DataTable)
        if not (0 <= table.cursor_row < len(self._steps)):
            return
        step = self._steps[table.cursor_row]

        def _on_confirm(ok: bool) -> None:
            if not ok:
                return
            planning_service.delete_ritual_step(step["id"])
            self.notify_ok("Шаг удалён.")
            self.refresh_data()

        self.app.push_screen(
            ConfirmModal("Удалить шаг", f"Удалить шаг «{step['text']}» из блока «{step['block']}»?"),
            _on_confirm,
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "rit-add":
            self._add_step()
        elif event.button.id == "rit-del":
            self._delete_step()

    def handle_view_key(self, key: str) -> bool:
        if key == "a":
            self._add_step()
            return True
        if key == "d":
            self._delete_step()
            return True
        return False
