# -*- coding: utf-8 -*-
"""Экран 2: Трекер привычек (матрица 7 дней, отметки ✔/✘ с причиной, CRUD привычек)."""

from datetime import date

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, DataTable, Static

from fckall.services import goals as goals_service
from fckall.services import habits as habits_service
from fckall.services.constants import WEEKDAYS_SHORT
from fckall.services.errors import ServiceError
from fckall.tui.modals.confirm import ConfirmModal
from fckall.tui.modals.forms import FieldSpec, FormModal
from fckall.tui.modals.mark import MarkHabitModal
from fckall.tui.views.base import BaseSectionView


class TrackerView(BaseSectionView):
    SECTION_ID = "tracker"
    FOOTER_HINTS = [
        ("Space", "✔"),
        ("x", "✘ Причина"),
        ("a", "Добавить"),
        ("p", "Пауза"),
        ("d", "Удалить"),
    ]

    def __init__(self):
        super().__init__()
        self._state: dict = {}
        self._days: list[str] = []
        self._habits: list = []

    def compose(self) -> ComposeResult:
        yield Static("ТРЕКЕР ПРИВЫЧЕК (7 ДНЕЙ)", classes="section-header")
        with Horizontal(classes="toolbar"):
            yield Button("+ Привычка [a]", id="tr-add", classes="primary-btn")
            yield Button("✔ Выполнено [Space]", id="tr-ok")
            yield Button("✘ Пропуск [x]", id="tr-miss")
            yield Button("Пауза/Актив [p]", id="tr-toggle")
            yield Button("Удалить [d]", id="tr-del", classes="danger-btn")
        yield DataTable(id="tracker-table", cursor_type="cell")
        yield Static("", id="tracker-info", classes="panel-box")

    def refresh_data(self) -> None:
        state = habits_service.get_tracker_state()
        self._state = state
        self._days = state["days"]
        self._habits = list(state["habits"])
        mark_map = state["mark_map"]
        week_stats = state["week_stats"]
        sym = self.sym

        table = self.query_one("#tracker-table", DataTable)
        prev_coord = table.cursor_coordinate
        table.clear(columns=True)

        day_cols = []
        for d in self._days:
            dt = date.fromisoformat(d)
            day_cols.append(f"{WEEKDAYS_SHORT[dt.weekday()]} {dt.strftime('%d.%m')}")
        table.add_columns("Привычка", *day_cols, "Нед.")

        for h in self._habits:
            prefix = "" if h["active"] else "[пауза] "
            row = [f"{prefix}{h['name']}"]
            for d in self._days:
                m = mark_map.get((h["id"], d))
                if m is None:
                    row.append(sym.empty)
                elif m["mark"] == 1:
                    row.append(sym.ok)
                else:
                    row.append(sym.miss)
            st = week_stats.get(h["id"])
            pct = f"{st['percent']}%" if st and st["percent"] is not None else "—"
            row.append(pct)
            table.add_row(*row)

        if self._habits:
            r = min(prev_coord.row, len(self._habits) - 1)
            c = min(max(prev_coord.column, 1), len(self._days))
            table.move_cursor(row=r, column=c)

        self._update_info()

    def _current_cell_target(self):
        if not self._habits:
            return None, None
        table = self.query_one("#tracker-table", DataTable)
        row_idx = table.cursor_row
        col_idx = table.cursor_column
        if not (0 <= row_idx < len(self._habits)):
            return None, None
        habit = self._habits[row_idx]
        # Колонки 1..7 соответствуют self._days[0..6]; иначе берём последний день (сегодня)
        day_idx = col_idx - 1 if 1 <= col_idx <= len(self._days) else len(self._days) - 1
        return habit, self._days[day_idx]

    def _update_info(self) -> None:
        habit, day = self._current_cell_target()
        info = self.query_one("#tracker-info", Static)
        if not habit:
            info.update("Привычек пока нет. Нажмите [a], чтобы добавить первую привычку.")
            return
        m = self._state.get("mark_map", {}).get((habit["id"], day))
        status = "не отмечено"
        if m is not None:
            status = f"{self.sym.ok} выполнено" if m["mark"] == 1 else f"{self.sym.miss} пропуск ({m['reason']})"
        goal_str = f"Цель: [{habit['goal_rank']}] {habit['goal_name']}" if habit["goal_name"] else "Без привязки к цели"
        info.update(f"Выбрано: {habit['name']} | Дата: {day} | Статус: {status} | {goal_str}")

    def on_data_table_cell_highlighted(self, event: DataTable.CellHighlighted) -> None:
        self._update_info()

    def _mark_ok(self) -> None:
        habit, day = self._current_cell_target()
        if not habit:
            self.notify_err("Нет выбранной привычки.")
            return
        try:
            habits_service.set_habit_mark(habit["id"], day, 1)
        except ServiceError as exc:
            self.notify_err(str(exc))
            return
        self.notify_ok(f"{habit['name']} ({day}): {self.sym.ok}")
        self.refresh_data()
        self.sync_app_chrome()

    def _mark_miss(self) -> None:
        habit, day = self._current_cell_target()
        if not habit:
            self.notify_err("Нет выбранной привычки.")
            return
        existing = self._state.get("mark_map", {}).get((habit["id"], day))
        cur_reason = existing["reason"] if existing else ""

        def _on_done(res: dict | None) -> None:
            if not res:
                return
            try:
                habits_service.set_habit_mark(
                    habit["id"], day, int(res["mark"]), str(res["reason"])
                )
            except ServiceError as exc:
                self.notify_err(str(exc))
                return
            self.notify_ok(f"{habit['name']} ({day}): сохранено.")
            self.refresh_data()
            self.sync_app_chrome()

        self.app.push_screen(MarkHabitModal(habit["name"], day, 0, cur_reason), _on_done)

    def _add_habit(self) -> None:
        goals = goals_service.list_goal_choices()
        opts = [("— Без цели —", "")] + [(g["goal"], str(g["id"])) for g in goals]
        fields = [
            FieldSpec("name", "Название привычки", placeholder="Например: Тренировка 30 мин"),
            FieldSpec("goal_id", "Привязка к цели", kind="select", value="", options=opts),
        ]

        def _on_submit(data: dict | None) -> None:
            if not data:
                return
            try:
                habits_service.create_habit(str(data["name"]), data["goal_id"] or None)
            except ServiceError as exc:
                self.notify_err(str(exc))
                return
            self.notify_ok("Привычка добавлена.")
            self.refresh_data()
            self.sync_app_chrome()

        self.app.push_screen(FormModal("Новая привычка", fields, "Добавить"), _on_submit)

    def _toggle_habit(self) -> None:
        habit, _ = self._current_cell_target()
        if not habit:
            return
        new_active = habits_service.toggle_habit(habit["id"])
        if new_active is not None:
            self.notify_ok("Привычка активна." if new_active else "Привычка на паузе.")
            self.refresh_data()
            self.sync_app_chrome()

    def _delete_habit(self) -> None:
        habit, _ = self._current_cell_target()
        if not habit:
            return

        def _on_confirm(ok: bool) -> None:
            if not ok:
                return
            habits_service.delete_habit(habit["id"])
            self.notify_ok("Привычка удалена.")
            self.refresh_data()
            self.sync_app_chrome()

        self.app.push_screen(
            ConfirmModal("Удалить привычку", f"Удалить «{habit['name']}» вместе с её отметками?"),
            _on_confirm,
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "tr-add":
            self._add_habit()
        elif bid == "tr-ok":
            self._mark_ok()
        elif bid == "tr-miss":
            self._mark_miss()
        elif bid == "tr-toggle":
            self._toggle_habit()
        elif bid == "tr-del":
            self._delete_habit()

    def handle_view_key(self, key: str) -> bool:
        table = self.query_one("#tracker-table", DataTable)
        if key == "h":
            table.action_cursor_left()
            return True
        if key == "l":
            table.action_cursor_right()
            return True
        if key == "j":
            table.action_cursor_down()
            return True
        if key == "k":
            table.action_cursor_up()
            return True
        if key == "space":
            self._mark_ok()
            return True
        if key == "x":
            self._mark_miss()
            return True
        if key == "a":
            self._add_habit()
            return True
        if key == "p":
            self._toggle_habit()
            return True
        if key == "d":
            self._delete_habit()
            return True
        return False
