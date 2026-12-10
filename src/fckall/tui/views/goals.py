# -*- coding: utf-8 -*-
"""Экран 5: Цели (ранги A/B/C, лимит <= 2 активных A, карточка деталей, CRUD, пауза)."""

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DataTable, Static

from fckall.services import goals as goals_service
from fckall.services.constants import RANK_LABELS, RANKS
from fckall.services.errors import ServiceError
from fckall.tui.modals.confirm import ConfirmModal
from fckall.tui.modals.forms import FieldSpec, FormModal
from fckall.tui.views.base import BaseSectionView


class GoalsView(BaseSectionView):
    SECTION_ID = "goals"
    FOOTER_HINTS = [
        ("a", "Создать"),
        ("e", "Правка"),
        ("p", "Пауза/Актив"),
        ("d", "Удалить"),
    ]

    def __init__(self):
        super().__init__()
        self._goals: list = []
        self._active_a: int = 0

    def compose(self) -> ComposeResult:
        yield Static("", id="goals-header", classes="section-header")
        with Horizontal(classes="toolbar"):
            yield Button("+ Цель [a]", id="g-add", classes="primary-btn")
            yield Button("Правка [e]", id="g-edit")
            yield Button("Пауза/Актив [p]", id="g-toggle")
            yield Button("Удалить [d]", id="g-del", classes="danger-btn")
        with Horizontal(classes="two-col"):
            with Vertical(classes="col-left"):
                yield DataTable(id="goals-table", cursor_type="row")
            with Vertical(classes="col-right"):
                yield Static("Детали выбранной цели", classes="panel-box-title")
                yield Static("", id="goal-detail", classes="panel-box")

    def on_mount(self) -> None:
        table = self.query_one("#goals-table", DataTable)
        table.add_columns("Ранг", "Статус", "Цель", "Норма / Минимум")
        self.refresh_data()

    def refresh_data(self) -> None:
        data = goals_service.list_goals()
        self._goals = list(data["goals"])
        self._active_a = data["active_a"]
        self.query_one("#goals-header", Static).update(
            f"ЦЕЛИ  {self.sym.sep}  Активных целей ранга A: {self._active_a} / 2  (всего: {len(self._goals)})"
        )
        table = self.query_one("#goals-table", DataTable)
        prev = table.cursor_row
        table.clear()
        for g in self._goals:
            st = "Активна" if g["active"] else "Пауза"
            nm = f"{g['norm'] or '—'} / {g['minimum'] or '—'}"
            table.add_row(g["rank"], st, g["goal"], nm)
        if self._goals:
            table.move_cursor(row=min(prev, len(self._goals) - 1))
        self._render_detail()

    def _selected_goal(self):
        if not self._goals:
            return None
        table = self.query_one("#goals-table", DataTable)
        if 0 <= table.cursor_row < len(self._goals):
            return self._goals[table.cursor_row]
        return None

    def _render_detail(self) -> None:
        g = self._selected_goal()
        box = self.query_one("#goal-detail", Static)
        if not g:
            box.update("Целей пока нет. Нажмите [a], чтобы добавить первую цель (ранг A, B или C).")
            return
        lines = [
            f"Цель: {g['goal']}  [{RANK_LABELS.get(g['rank'], g['rank'])}]",
            f"Статус: {'Активна' if g['active'] else 'На паузе'}",
            f"Результат: {g['result'] or '—'}",
            f"Срок: {g['deadline'] or '—'}",
            f"Зачем: {g['serves'] or '—'}",
            f"Процесс: {g['process'] or '—'}",
            f"Норма: {g['norm'] or '—'}",
            f"Минимум (на трудный день): {g['minimum'] or '—'}",
            f"Триггер: {g['trigger'] or '—'}",
            f"Недельная метрика: {g['weekly_metric'] or '—'}",
        ]
        box.update("\n".join(lines))

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        self._render_detail()

    def _goal_fields(self, g=None) -> list[FieldSpec]:
        rank_opts = [(RANK_LABELS[r], r) for r in RANKS]
        return [
            FieldSpec("goal", "Название цели *", value=g["goal"] if g else "", placeholder="Например: Силовые 3 раза/нед"),
            FieldSpec("rank", "Ранг (A <= 2 активных)", kind="select", value=g["rank"] if g else "A", options=rank_opts),
            FieldSpec("result", "Конкретный результат", value=g["result"] if g else ""),
            FieldSpec("deadline", "Срок", value=g["deadline"] if g else "", placeholder="2026-12-31"),
            FieldSpec("serves", "Зачем (смысл)", value=g["serves"] if g else ""),
            FieldSpec("process", "Ежедневный процесс", value=g["process"] if g else ""),
            FieldSpec("norm", "Норма", value=g["norm"] if g else "", placeholder="45 мин"),
            FieldSpec("minimum", "Минимум на трудный день", value=g["minimum"] if g else "", placeholder="10 мин"),
            FieldSpec("trigger", "Триггер запуска", value=g["trigger"] if g else ""),
            FieldSpec("weekly_metric", "Недельная метрика", value=g["weekly_metric"] if g else ""),
        ]

    def _add_goal(self) -> None:
        def _on_submit(data: dict | None) -> None:
            if not data:
                return
            try:
                goals_service.create_goal(
                    str(data["goal"]),
                    str(data["rank"]),
                    result=str(data["result"]),
                    deadline=str(data["deadline"]),
                    serves=str(data["serves"]),
                    process=str(data["process"]),
                    norm=str(data["norm"]),
                    minimum=str(data["minimum"]),
                    trigger=str(data["trigger"]),
                    weekly_metric=str(data["weekly_metric"]),
                )
            except ServiceError as exc:
                self.notify_err(str(exc))
                return
            self.notify_ok("Цель добавлена.")
            self.refresh_data()
            self.sync_app_chrome()

        self.app.push_screen(FormModal("Новая цель", self._goal_fields(), "Добавить"), _on_submit)

    def _edit_goal(self) -> None:
        g = self._selected_goal()
        if not g:
            self.notify_err("Нет выбранной цели.")
            return

        def _on_submit(data: dict | None) -> None:
            if not data:
                return
            try:
                goals_service.update_goal(
                    g["id"],
                    goal=str(data["goal"]),
                    rank=str(data["rank"]),
                    result=str(data["result"]),
                    deadline=str(data["deadline"]),
                    serves=str(data["serves"]),
                    process=str(data["process"]),
                    norm=str(data["norm"]),
                    minimum=str(data["minimum"]),
                    trigger=str(data["trigger"]),
                    weekly_metric=str(data["weekly_metric"]),
                )
            except ServiceError as exc:
                self.notify_err(str(exc))
                return
            self.notify_ok("Цель обновлена.")
            self.refresh_data()

        self.app.push_screen(FormModal("Редактировать цель", self._goal_fields(g), "Сохранить"), _on_submit)

    def _toggle_goal(self) -> None:
        g = self._selected_goal()
        if not g:
            return
        try:
            new_active = goals_service.toggle_goal(g["id"])
        except ServiceError as exc:
            self.notify_err(str(exc))
            return
        if new_active is not None:
            self.notify_ok("Цель активирована." if new_active else "Цель поставлена на паузу.")
            self.refresh_data()
            self.sync_app_chrome()

    def _delete_goal(self) -> None:
        g = self._selected_goal()
        if not g:
            return

        def _on_confirm(ok: bool) -> None:
            if not ok:
                return
            goals_service.delete_goal(g["id"])
            self.notify_ok("Цель удалена (привычки и блоки сохранены без привязки).")
            self.refresh_data()
            self.sync_app_chrome()

        self.app.push_screen(ConfirmModal("Удалить цель", f"Удалить цель «{g['goal']}»?"), _on_confirm)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "g-add":
            self._add_goal()
        elif bid == "g-edit":
            self._edit_goal()
        elif bid == "g-toggle":
            self._toggle_goal()
        elif bid == "g-del":
            self._delete_goal()

    def handle_view_key(self, key: str) -> bool:
        if key == "a":
            self._add_goal()
            return True
        if key == "e":
            self._edit_goal()
            return True
        if key == "p":
            self._toggle_goal()
            return True
        if key == "d":
            self._delete_goal()
            return True
        return False
