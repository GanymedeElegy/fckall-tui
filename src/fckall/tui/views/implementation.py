# -*- coding: utf-8 -*-
"""Экран 8: План внедрения (фазы 0–3, текущая фаза, чекбоксы задач и критерии перехода)."""

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, DataTable, Static

from fckall.services import planning as planning_service
from fckall.services.errors import ServiceError
from fckall.tui.views.base import BaseSectionView


class ImplementationView(BaseSectionView):
    SECTION_ID = "implementation"
    FOOTER_HINTS = [
        ("Space", "Выполнено/Нет"),
        ("f", "Сделать фазой"),
    ]

    def __init__(self):
        super().__init__()
        self._state: dict = {}
        self._rows: list[tuple[str, str, str, str]] = []  # (phase, task_key, text, criterion)

    def compose(self) -> ComposeResult:
        yield Static("", id="impl-header", classes="section-header")
        with Horizontal(classes="toolbar"):
            yield Button("Фаза 0", id="imp-p0")
            yield Button("Фаза 1", id="imp-p1")
            yield Button("Фаза 2", id="imp-p2")
            yield Button("Фаза 3", id="imp-p3")
            yield Button("Отметить задачу [Space]", id="imp-toggle", classes="primary-btn")
        yield DataTable(id="impl-table", cursor_type="row")
        yield Static("", id="impl-criterion", classes="panel-box")

    def on_mount(self) -> None:
        table = self.query_one("#impl-table", DataTable)
        table.add_columns("Статус", "Фаза", "Задача")
        self.refresh_data()

    def refresh_data(self) -> None:
        state = planning_service.get_implementation_state()
        self._state = state
        cur = state["current_phase"]
        progress = state["progress"]
        sym = self.sym

        cur_info = next((p for p in state["phases"] if p["phase"] == cur), state["phases"][0])
        self.query_one("#impl-header", Static).update(
            f"ПЛАН ВНЕДРЕНИЯ  {sym.sep}  Текущая: {cur_info['title']}"
        )

        table = self.query_one("#impl-table", DataTable)
        prev = table.cursor_row
        table.clear()
        self._rows = []
        for p in state["phases"]:
            mark_phase = "*" if p["phase"] == cur else " "
            for task_key, task_text in p["tasks"]:
                done = bool(progress.get(task_key))
                table.add_row(
                    sym.check_on if done else sym.check_off,
                    f"{mark_phase}Фаза {p['phase']}",
                    task_text,
                )
                self._rows.append((p["phase"], task_key, task_text, p["criterion"]))
        if self._rows:
            table.move_cursor(row=min(prev, len(self._rows) - 1))
        self._update_criterion()

    def _selected_row(self):
        if not self._rows:
            return None
        table = self.query_one("#impl-table", DataTable)
        if 0 <= table.cursor_row < len(self._rows):
            return self._rows[table.cursor_row]
        return None

    def _update_criterion(self) -> None:
        row = self._selected_row()
        box = self.query_one("#impl-criterion", Static)
        if not row:
            box.update("")
            return
        phase, _, _, crit = row
        box.update(f"Критерий перехода (Фаза {phase}): {crit}")

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        self._update_criterion()

    def _toggle_task(self) -> None:
        row = self._selected_row()
        if not row:
            return
        _, task_key, _, _ = row
        cur_done = bool(self._state.get("progress", {}).get(task_key))
        try:
            planning_service.set_implementation_task(task_key, not cur_done)
        except ServiceError as exc:
            self.notify_err(str(exc))
            return
        self.refresh_data()

    def _set_phase(self, phase: str) -> None:
        try:
            planning_service.set_implementation_phase(phase)
        except ServiceError as exc:
            self.notify_err(str(exc))
            return
        self.notify_ok(f"Установлена текущая фаза: {phase}")
        self.refresh_data()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid in ("imp-p0", "imp-p1", "imp-p2", "imp-p3"):
            self._set_phase(bid[-1])
        elif bid == "imp-toggle":
            self._toggle_task()

    def handle_view_key(self, key: str) -> bool:
        if key in ("space", "enter"):
            self._toggle_task()
            return True
        if key == "f":
            row = self._selected_row()
            if row:
                self._set_phase(row[0])
            return True
        return False
