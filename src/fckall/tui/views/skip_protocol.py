# -*- coding: utf-8 -*-
"""Экран 10: Протокол пропуска (дыхательный таймер 4с/6с, возврат, история)."""

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, DataTable, Static

from fckall.core import models
from fckall.services import analysis as analysis_service
from fckall.services.constants import SKIP_CORRECTIONS, SKIP_REASONS
from fckall.services.errors import ServiceError
from fckall.tui.modals.confirm import ConfirmModal
from fckall.tui.modals.forms import FieldSpec, FormModal
from fckall.tui.views.base import BaseSectionView
from fckall.tui.widgets.charts import horizontal_bar


class SkipProtocolView(BaseSectionView):
    SECTION_ID = "skip_protocol"
    FOOTER_HINTS = [
        ("b", "Дыхание 4/6"),
        ("a", "Записать пропуск"),
        ("e", "Отметить возврат"),
        ("d", "Удалить"),
    ]

    def __init__(self):
        super().__init__()
        self._skips: list = []
        self._habits: list = []
        self._reminders: dict = {}
        # Состояние дыхательного таймера: 4с вдох, 6с выдох, 4 цикла
        self._breath_running = False
        self._breath_cycle = 0
        self._breath_max_cycles = 4
        self._breath_phase = "inhale"  # "inhale" (4s) | "exhale" (6s)
        self._breath_sec = 0

    def compose(self) -> ComposeResult:
        yield Static("ПРОТОКОЛ ПРОПУСКА И ВОЗВРАТА", classes="section-header")
        with Horizontal(classes="toolbar"):
            yield Button("Дыхание 4с/6с [b]", id="sp-breath", classes="primary-btn")
            yield Button("+ Пропуск [a]", id="sp-add")
            yield Button("Возврат/Правка [e]", id="sp-edit")
            yield Button("Удалить [d]", id="sp-del", classes="danger-btn")
        yield Static("", id="sp-breath-box", classes="panel-box")
        yield Static("", id="sp-reminders", classes="panel-box")
        yield DataTable(id="sp-table", cursor_type="row")

    def on_mount(self) -> None:
        table = self.query_one("#sp-table", DataTable)
        table.add_columns("Дата", "Привычка", "Причина", "Заземл.", "Возврат", "Правка")
        self.set_interval(1.0, self._tick_breath)
        self._render_breath()
        self.refresh_data()

    def refresh_data(self) -> None:
        state = analysis_service.get_skip_protocol()
        self._skips = list(state["skips"])
        self._habits = list(state["habits"])
        self._reminders = state["reminders"]
        sym = self.sym

        rem_box = self.query_one("#sp-reminders", Static)
        if self._reminders:
            lines = [f"{sym.warn} Незакрытые возвраты (срок 24ч):"]
            for rid, r in self._reminders.items():
                slot = f"слот {r['slot']} ({r['slot_title']})" if r["slot"] else f"дедлайн {r['deadline']}"
                mn = f" | мин: {r['minimum']}" if r["minimum"] else ""
                lines.append(f"  {sym.bullet} {r['name'] or 'Без привычки'}: {slot}{mn}")
            rem_box.update("\n".join(lines))
            rem_box.styles.display = "block"
        else:
            rem_box.styles.display = "none"

        table = self.query_one("#sp-table", DataTable)
        prev = table.cursor_row
        table.clear()
        for s in self._skips:
            table.add_row(
                s["date"],
                s["habit_name"] or "—",
                s["reason"],
                sym.ok if s["grounding_done"] else sym.empty,
                sym.ok if s["minimum_done"] else sym.empty,
                (s["correction"] or "—")[:28],
            )
        if self._skips:
            table.move_cursor(row=min(prev, len(self._skips) - 1))

    def _toggle_breath(self) -> None:
        if self._breath_running:
            self._breath_running = False
            self._render_breath()
            return
        self._breath_running = True
        self._breath_cycle = 1
        self._breath_phase = "inhale"
        self._breath_sec = 0
        self._render_breath()

    def _tick_breath(self) -> None:
        if not self._breath_running:
            return
        self._breath_sec += 1
        limit = 4 if self._breath_phase == "inhale" else 6
        if self._breath_sec >= limit:
            self._breath_sec = 0
            if self._breath_phase == "inhale":
                self._breath_phase = "exhale"
            else:
                if self._breath_cycle >= self._breath_max_cycles:
                    self._breath_running = False
                    self.notify_ok("Заземление завершено (4 цикла 4с/6с). Теперь сделайте минимум.")
                else:
                    self._breath_cycle += 1
                    self._breath_phase = "inhale"
        self._render_breath()

    def _render_breath(self) -> None:
        box = self.query_one("#sp-breath-box", Static)
        if not self._breath_running:
            box.update(
                "Заземление (дыхательный таймер 4с вдох / 6с выдох, 4 цикла): "
                "нажмите [b] для старта."
            )
            return
        limit = 4 if self._breath_phase == "inhale" else 6
        label = "ВДОХ (4с)" if self._breath_phase == "inhale" else "ВЫДОХ (6с)"
        bar = horizontal_bar(self._breath_sec + 1, limit, 20, self.sym)
        box.update(
            f"Дыхание цикл {self._breath_cycle}/{self._breath_max_cycles} — "
            f"{label}: {self._breath_sec + 1}/{limit}с  [{bar}]  ([b] стоп)"
        )

    def _selected_skip(self):
        if not self._skips:
            return None
        table = self.query_one("#sp-table", DataTable)
        if 0 <= table.cursor_row < len(self._skips):
            return self._skips[table.cursor_row]
        return None

    def _add_skip(self) -> None:
        habit_opts = [("— Без привычки —", "")] + [(h["name"], str(h["id"])) for h in self._habits]
        reason_opts = [(f"{r} — {SKIP_CORRECTIONS[r]}", r) for r in SKIP_REASONS]
        fields = [
            FieldSpec("date", "Дата (ГГГГ-ММ-ДД)", value=models.today_str()),
            FieldSpec("habit_id", "Привычка", kind="select", value="", options=habit_opts),
            FieldSpec("reason", "Причина пропуска", kind="select", value=SKIP_REASONS[0], options=reason_opts),
        ]

        def _on_submit(data: dict | None) -> None:
            if not data:
                return
            try:
                analysis_service.add_skip_protocol(
                    reason=str(data["reason"]),
                    date_str=str(data["date"]),
                    habit_id=data["habit_id"] or None,
                )
            except ServiceError as exc:
                self.notify_err(str(exc))
                return
            self.notify_ok("Пропуск зафиксирован. Следующий шаг — дыхание [b].")
            self.refresh_data()
            self.sync_app_chrome()

        self.app.push_screen(FormModal("Фиксация пропуска", fields, "Записать"), _on_submit)

    def _edit_skip(self) -> None:
        s = self._selected_skip()
        if not s:
            self.notify_err("Нет выбранной записи пропуска.")
            return
        hint = SKIP_CORRECTIONS.get(s["reason"], "")
        fields = [
            FieldSpec("grounding_done", "Заземление выполнено (дыхание 4с/6с)", kind="checkbox", value=bool(s["grounding_done"])),
            FieldSpec("minimum_done", "Вернулся / минимум выполнен", kind="checkbox", value=bool(s["minimum_done"])),
            FieldSpec("correction", f"Правка среды / след. шаг (подсказка: {hint})", value=s["correction"] or ""),
        ]

        def _on_submit(data: dict | None) -> None:
            if not data:
                return
            analysis_service.update_skip_protocol(
                s["id"],
                grounding_done=bool(data["grounding_done"]),
                minimum_done=bool(data["minimum_done"]),
                correction=str(data["correction"]),
            )
            self.notify_ok("Протокол обновлён.")
            self.refresh_data()
            self.sync_app_chrome()

        self.app.push_screen(FormModal("Возврат после пропуска", fields, "Сохранить"), _on_submit)

    def _delete_skip(self) -> None:
        s = self._selected_skip()
        if not s:
            return

        def _on_confirm(ok: bool) -> None:
            if not ok:
                return
            analysis_service.delete_skip_protocol(s["id"])
            self.notify_ok("Запись удалена.")
            self.refresh_data()
            self.sync_app_chrome()

        self.app.push_screen(ConfirmModal("Удалить запись", f"Удалить запись пропуска от {s['date']}?"), _on_confirm)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "sp-breath":
            self._toggle_breath()
        elif bid == "sp-add":
            self._add_skip()
        elif bid == "sp-edit":
            self._edit_skip()
        elif bid == "sp-del":
            self._delete_skip()

    def handle_view_key(self, key: str) -> bool:
        if key == "b":
            self._toggle_breath()
            return True
        if key == "a":
            self._add_skip()
            return True
        if key == "e":
            self._edit_skip()
            return True
        if key == "d":
            self._delete_skip()
            return True
        return False
