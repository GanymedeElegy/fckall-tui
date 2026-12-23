# -*- coding: utf-8 -*-
"""Экран 13: Защитный контур (потолок нагрузки, стоп-маркеры, чеклист 5 признаков навязчивости)."""

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, DataTable, Static

from fckall.services import analysis as analysis_service
from fckall.services.constants import OBSESSIVENESS_QUESTIONS
from fckall.services.errors import ServiceError
from fckall.tui.modals.confirm import ConfirmModal
from fckall.tui.modals.forms import FieldSpec, FormModal
from fckall.tui.views.base import BaseSectionView


class ProtectionView(BaseSectionView):
    SECTION_ID = "protection"
    FOOTER_HINTS = [
        ("e", "Нагрузки/Контур"),
        ("o", "Тест 5 признаков"),
        ("a", "+Стоп-маркер"),
        ("d", "Удалить маркер"),
    ]

    def __init__(self):
        super().__init__()
        self._state: dict = {}
        self._markers: list = []

    def compose(self) -> ComposeResult:
        yield Static("ЗАЩИТНЫЙ КОНТУР И ПРОФИЛАКТИКА ВЫГОРАНИЯ", classes="section-header")
        with Horizontal(classes="toolbar"):
            yield Button("Потолок нагрузки [e]", id="pr-edit", classes="primary-btn")
            yield Button("Тест навязчивости (5) [o]", id="pr-obs")
            yield Button("+ Стоп-маркер [a]", id="pr-add-m")
            yield Button("Удалить маркер [d]", id="pr-del-m", classes="danger-btn")
        yield Static("", id="pr-summary", classes="panel-box")
        yield Static("", id="pr-obs-box", classes="panel-box")
        yield Static("Личные стоп-маркеры:", classes="panel-box-title")
        yield DataTable(id="pr-markers-table", cursor_type="row")

    def on_mount(self) -> None:
        table = self.query_one("#pr-markers-table", DataTable)
        table.add_columns("Активен", "Стоп-маркер")
        self.refresh_data()

    def refresh_data(self) -> None:
        state = analysis_service.get_protection()
        self._state = state
        self._markers = list(state["markers"])
        s = state["settings"]
        sym = self.sym

        signals = state["signals"]
        sig_str = f"{sym.warn} Сработали: " + "; ".join(signals) if signals else f"{sym.ok} Автоматические стоп-сигналы в норме"
        self.query_one("#pr-summary", Static).update(
            f"Потолок нагрузки/нед: {s['weekly_load_ceiling'] or '—'}  {sym.sep}  "
            f"Сон: {s['sleep_min']}–{s['sleep_max']} ч  {sym.sep}  Свободный день: {s['free_day'] or '—'}\n"
            f"Разгрузка: {s['deload_week'] or '—'}  {sym.sep}  Внешний контролёр: {s['external_controller'] or '—'}\n"
            f"План Б: {s['plan_b'] or '—'}\n"
            f"{sig_str}"
        )

        obs_lines = [f"Самопроверка навязчивости: отмечено {state['obs_count']} из {len(OBSESSIVENESS_QUESTIONS)} (нажмите [o])"]
        for item in state["obs"]:
            mark = sym.check_on if item["a"] else sym.check_off
            obs_lines.append(f"  {mark} {item['q']}")
        self.query_one("#pr-obs-box", Static).update("\n".join(obs_lines))

        table = self.query_one("#pr-markers-table", DataTable)
        prev = table.cursor_row
        table.clear()
        for m in self._markers:
            table.add_row(sym.ok if m["active"] else sym.empty, m["text"])
        if self._markers:
            table.move_cursor(row=min(prev, len(self._markers) - 1))

    def _edit_contour(self) -> None:
        s = self._state.get("settings", {})
        fields = [
            FieldSpec("weekly_load_ceiling", "Потолок нагрузки в неделю (например 15 ч)", value=s.get("weekly_load_ceiling", "")),
            FieldSpec("sleep_min", "Минимум сна (ч)", value=s.get("sleep_min", "7")),
            FieldSpec("sleep_max", "Максимум сна (ч)", value=s.get("sleep_max", "9")),
            FieldSpec("free_day", "Свободный день недели", value=s.get("free_day", "")),
            FieldSpec("deload_week", "Разгрузочная неделя", value=s.get("deload_week", "")),
            FieldSpec("external_controller", "Внешний контролёр (тренер/врач/друг)", value=s.get("external_controller", "")),
            FieldSpec("plan_b", "План Б при срыве/болезни", value=s.get("plan_b", "")),
        ]

        def _on_submit(data: dict | None) -> None:
            if not data:
                return
            try:
                analysis_service.save_protection({k: str(v) for k, v in data.items()})
            except ServiceError as exc:
                self.notify_err(str(exc))
                return
            self.notify_ok("Параметры защитного контура сохранены.")
            self.refresh_data()

        self.app.push_screen(FormModal("Параметры защитного контура", fields, "Сохранить"), _on_submit)

    def _edit_obs(self) -> None:
        obs = self._state.get("obs", [])
        fields = [
            FieldSpec(f"obs_{i}", q, kind="checkbox", value=bool(obs[i]["a"]) if i < len(obs) else False)
            for i, q in enumerate(OBSESSIVENESS_QUESTIONS)
        ]

        def _on_submit(data: dict | None) -> None:
            if not data:
                return
            flags = [bool(data.get(f"obs_{i}")) for i in range(len(OBSESSIVENESS_QUESTIONS))]
            analysis_service.save_protection({}, obs_flags=flags)
            self.notify_ok("Самопроверка навязчивости сохранена.")
            self.refresh_data()

        self.app.push_screen(FormModal("Самопроверка: 5 признаков навязчивости", fields, "Сохранить"), _on_submit)

    def _add_marker(self) -> None:
        fields = [FieldSpec("text", "Текст стоп-маркера *", placeholder="Например: Раздражительность 3 дня подряд")]

        def _on_submit(data: dict | None) -> None:
            if not data:
                return
            try:
                analysis_service.add_stop_marker(str(data["text"]))
            except ServiceError as exc:
                self.notify_err(str(exc))
                return
            self.notify_ok("Стоп-маркер добавлен.")
            self.refresh_data()

        self.app.push_screen(FormModal("Новый стоп-маркер", fields, "Добавить"), _on_submit)

    def _delete_marker(self) -> None:
        if not self._markers:
            return
        table = self.query_one("#pr-markers-table", DataTable)
        if not (0 <= table.cursor_row < len(self._markers)):
            return
        m = self._markers[table.cursor_row]

        def _on_confirm(ok: bool) -> None:
            if not ok:
                return
            analysis_service.delete_stop_marker(m["id"])
            self.notify_ok("Стоп-маркер удалён.")
            self.refresh_data()

        self.app.push_screen(ConfirmModal("Удалить стоп-маркер", f"Удалить «{m['text']}»?"), _on_confirm)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "pr-edit":
            self._edit_contour()
        elif bid == "pr-obs":
            self._edit_obs()
        elif bid == "pr-add-m":
            self._add_marker()
        elif bid == "pr-del-m":
            self._delete_marker()

    def handle_view_key(self, key: str) -> bool:
        if key == "e":
            self._edit_contour()
            return True
        if key == "o":
            self._edit_obs()
            return True
        if key == "a":
            self._add_marker()
            return True
        if key == "d":
            self._delete_marker()
            return True
        return False
