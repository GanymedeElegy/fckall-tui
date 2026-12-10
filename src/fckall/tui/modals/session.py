# -*- coding: utf-8 -*-
"""Модальный режим выполнения (сессия): выбор привычки, ритуал, минимум и секундомер."""

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Label, Select, Static

from fckall.core import models
from fckall.services import habits as habits_service
from fckall.services.errors import ServiceError


class SessionModal(ModalScreen[bool]):
    """Режим фокус-сессии на экране «Сегодня». Возвращает True если поставлена отметка ✔."""

    BINDINGS = [
        Binding("escape", "cancel", "Закрыть"),
        Binding("space", "toggle_timer", "Старт/Пауза"),
    ]

    def __init__(self, habits: list, ritual_map: dict):
        super().__init__()
        self.habits = habits
        self.ritual_map = ritual_map
        self.elapsed_sec = 0
        self.running = False
        self._timer = None

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-card"):
            yield Static("РЕЖИМ ВЫПОЛНЕНИЯ / ФОКУС-СЕССИЯ", classes="modal-title")
            with VerticalScroll():
                if self.habits:
                    yield Label("Привычка:")
                    opts = [(f"{h['name']}" + (f" (мин: {h['goal_minimum']})" if h['goal_minimum'] else ""), str(h["id"])) for h in self.habits]
                    yield Select(opts, value=opts[0][1], allow_blank=False, id="sess-habit")
                else:
                    yield Static("Нет активных привычек — сессия в свободном режиме.", classes="muted")

                yield Static("Таймер: 00:00", id="sess-clock", classes="panel-box-title")
                with Horizontal(classes="toolbar"):
                    yield Button("Старт [Space]", id="sess-start", classes="primary-btn")
                    yield Button("Сброс", id="sess-reset")

                if self.ritual_map:
                    yield Static("Стартовый ритуал (отмечайте шаги перед стартом):", classes="panel-box-title")
                    for b_idx, (block, steps) in enumerate(self.ritual_map.items()):
                        yield Static(f"[{block}]", classes="muted")
                        for idx, step in enumerate(steps):
                            yield Checkbox(f"{step['text']}", value=False, id=f"rit-{b_idx}-{idx}")

            with Horizontal(classes="modal-actions"):
                yield Button("Закрыть [Esc]", id="sess-close")
                if self.habits:
                    yield Button("Завершить и отметить ✔", id="sess-finish", classes="primary-btn")

    def on_mount(self) -> None:
        self._timer = self.set_interval(1.0, self._tick)

    def _tick(self) -> None:
        if not self.running:
            return
        self.elapsed_sec += 1
        self._update_clock()

    def _update_clock(self) -> None:
        mins, secs = divmod(self.elapsed_sec, 60)
        state = "ИДЁТ" if self.running else "ПАУЗА"
        self.query_one("#sess-clock", Static).update(f"Таймер: {mins:02d}:{secs:02d}  [{state}]")

    def action_toggle_timer(self) -> None:
        self.running = not self.running
        btn = self.query_one("#sess-start", Button)
        btn.label = "Пауза [Space]" if self.running else "Старт [Space]"
        self._update_clock()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "sess-start":
            self.action_toggle_timer()
        elif bid == "sess-reset":
            self.running = False
            self.elapsed_sec = 0
            self.query_one("#sess-start", Button).label = "Старт [Space]"
            self._update_clock()
        elif bid == "sess-close":
            self.dismiss(False)
        elif bid == "sess-finish":
            if self.habits:
                sel_val = self.query_one("#sess-habit", Select).value
                try:
                    hid = int(str(sel_val))
                    habits_service.set_habit_mark(hid, models.today_str(), 1)
                except (ValueError, ServiceError) as exc:
                    self.app.notify(str(exc), severity="error")
                    return
                self.app.notify("Сессия завершена: привычка отмечена ✔", severity="information")
                self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)
