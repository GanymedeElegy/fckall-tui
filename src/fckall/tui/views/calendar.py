# -*- coding: utf-8 -*-
"""Экран 3: Календарь (план 14 дней, недельные блоки CRUD, Google Calendar iCal в фоне)."""

from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, DataTable, Static

from fckall.services import calendar as calendar_service
from fckall.services.constants import RANKS, WEEKDAYS, WEEKDAYS_SHORT
from fckall.services.errors import ServiceError
from fckall.tui.modals.confirm import ConfirmModal
from fckall.tui.modals.forms import FieldSpec, FormModal
from fckall.tui.views.base import BaseSectionView


class CalendarView(BaseSectionView):
    SECTION_ID = "calendar"
    FOOTER_HINTS = [
        ("v", "План/Блоки"),
        ("a", "Блок"),
        ("e", "Правка"),
        ("d", "Удалить"),
        ("c", "Google iCal"),
        ("[/]", "Неделя"),
    ]

    def __init__(self):
        super().__init__()
        self._week: str | None = None
        self._mode: str = "agenda"  # "agenda" (14 дней) | "blocks" (недельные блоки)
        self._state: dict = {}
        self._blocks: list = []

    def compose(self) -> ComposeResult:
        yield Static("", id="cal-header", classes="section-header")
        with Horizontal(classes="toolbar"):
            yield Button("План 14д / Блоки [v]", id="cal-toggle-mode", classes="primary-btn")
            yield Button("+ Блок [a]", id="cal-add")
            yield Button("Правка [e]", id="cal-edit")
            yield Button("Удалить [d]", id="cal-del", classes="danger-btn")
            yield Button("Google iCal [c]", id="cal-google")
            yield Button("Sync [r]", id="cal-sync")
            yield Button("« Нед [", id="cal-prev")
            yield Button("Нед » ]", id="cal-next")
        yield Static("", id="cal-load", classes="panel-box")
        yield Static("", id="cal-agenda-box", classes="panel-box")
        yield DataTable(id="cal-blocks-table", cursor_type="row")

    def on_mount(self) -> None:
        table = self.query_one("#cal-blocks-table", DataTable)
        table.add_columns("День", "Время", "Мин", "Ранг", "Название", "Место")
        self.refresh_data()

    def refresh_data(self) -> None:
        state = calendar_service.get_calendar_state(week=self._week, days=14)
        self._state = state
        self._week = state["week_start"]
        self._blocks = list(state["blocks"])
        sym = self.sym

        mode_label = "ПЛАН НА 14 ДНЕЙ" if self._mode == "agenda" else "НЕДЕЛЬНЫЕ БЛОКИ"
        self.query_one("#cal-header", Static).update(
            f"КАЛЕНДАРЬ: {mode_label}  {sym.sep}  {state['week_range']}"
        )

        # Загрузка и статус Google Calendar
        load = state["planned_load"]
        g = (state["schedule"] or {}).get("google") or {}
        g_line = (
            f"Google iCal: подключён (обн.: {g.get('synced_label') or '—'})"
            if g.get("connected")
            else "Google iCal: не подключён (нажмите [c])"
        )
        if g.get("error"):
            g_line += f" | {sym.warn} {g['error']}"
        ceil_str = f" / потолок: {state['load_ceiling']}" if state["load_ceiling"] else ""
        self.query_one("#cal-load", Static).update(
            f"План недели: {load['total_hours']} ч ({load['blocks']} бл.){ceil_str}  {sym.sep}  {g_line}"
        )

        # План на 14 дней
        agenda_box = self.query_one("#cal-agenda-box", Static)
        table = self.query_one("#cal-blocks-table", DataTable)

        if self._mode == "agenda":
            lines: list[str] = []
            for d in state["schedule"].get("days", []):
                dt = d["date"]
                hdr = f"{WEEKDAYS_SHORT[dt.weekday()]} {dt.strftime('%d.%m')}" + (" (СЕГОДНЯ)" if d.get("today") else "")
                all_day = d.get("all_day", [])
                rows = d.get("rows", [])
                if not all_day and not rows:
                    lines.append(f"{hdr}: —")
                else:
                    lines.append(hdr)
                    for it in all_day:
                        lines.append(f"  [G] весь день  {it.get('title', '')}")
                    for it in rows:
                        src = "G" if it.get("source") == "google" else it.get("priority", "B")
                        tstr = f"{it['label']}–{it['until']}" if it.get("until") else it.get("label", "")
                        conf = f" {sym.warn}конфликт" if it.get("conflict") else ""
                        lines.append(f"  [{src}] {tstr}  {it.get('title', '')}{conf}")
            agenda_box.update("\n".join(lines) if lines else "Нет событий.")
            agenda_box.styles.display = "block"
            table.styles.display = "none"
        else:
            agenda_box.styles.display = "none"
            table.styles.display = "block"
            prev_row = table.cursor_row
            table.clear()
            for b in self._blocks:
                table.add_row(
                    WEEKDAYS_SHORT[b["weekday"]],
                    b["time"],
                    str(b["duration"]),
                    b["priority"],
                    b["title"],
                    b["place"] or "—",
                )
            if self._blocks:
                table.move_cursor(row=min(prev_row, len(self._blocks) - 1))

    def _selected_block(self):
        if not self._blocks or self._mode != "blocks":
            return None
        table = self.query_one("#cal-blocks-table", DataTable)
        idx = table.cursor_row
        if 0 <= idx < len(self._blocks):
            return self._blocks[idx]
        return None

    def _block_fields(self, block=None) -> list[FieldSpec]:
        day_opts = [(name, str(i)) for i, name in enumerate(WEEKDAYS)]
        rank_opts = [(r, r) for r in RANKS]
        goal_opts = [("— Без цели —", "")] + [
            (f"[{g['rank']}] {g['goal']}", str(g["id"]))
            for g in self._state.get("goals", [])
        ]
        return [
            FieldSpec("weekday", "День недели", kind="select", value=str(block["weekday"]) if block else "0", options=day_opts),
            FieldSpec("time", "Время начала (ЧЧ:ММ)", value=block["time"] if block else "09:00", placeholder="09:00"),
            FieldSpec("duration", "Длительность (мин, 5–1440)", value=str(block["duration"]) if block else "60"),
            FieldSpec("title", "Название блока", value=block["title"] if block else "", placeholder="Глубокая работа"),
            FieldSpec("priority", "Приоритет (A/B/C)", kind="select", value=block["priority"] if block else "A", options=rank_opts),
            FieldSpec("place", "Место", value=block["place"] if block else "", placeholder="Кабинет / Зал"),
            FieldSpec("goal_id", "Цель", kind="select", value=str(block["goal_id"] or "") if block else "", options=goal_opts),
        ]

    def _add_block(self) -> None:
        def _on_submit(data: dict | None) -> None:
            if not data:
                return
            try:
                calendar_service.create_block(
                    weekday=data["weekday"],
                    start_time=str(data["time"]),
                    duration=data["duration"],
                    title=str(data["title"]),
                    priority=str(data["priority"]),
                    place=str(data["place"]),
                    goal_id=data["goal_id"] or None,
                )
            except ServiceError as exc:
                self.notify_err(str(exc))
                return
            self.notify_ok("Блок добавлен.")
            self._mode = "blocks"
            self.refresh_data()
            self.sync_app_chrome()

        self.app.push_screen(FormModal("Новый блок расписания", self._block_fields(), "Добавить"), _on_submit)

    def _edit_block(self) -> None:
        b = self._selected_block()
        if not b:
            self.notify_err("Переключитесь в режим «Блоки» [v] и выберите блок.")
            return

        def _on_submit(data: dict | None) -> None:
            if not data:
                return
            try:
                calendar_service.update_block(
                    b["id"],
                    weekday=data["weekday"],
                    start_time=str(data["time"]),
                    duration=data["duration"],
                    title=str(data["title"]),
                    priority=str(data["priority"]),
                    place=str(data["place"]),
                    goal_id=data["goal_id"] or None,
                )
            except ServiceError as exc:
                self.notify_err(str(exc))
                return
            self.notify_ok("Блок обновлён.")
            self.refresh_data()

        self.app.push_screen(FormModal("Редактировать блок", self._block_fields(b), "Сохранить"), _on_submit)

    def _delete_block(self) -> None:
        b = self._selected_block()
        if not b:
            self.notify_err("Переключитесь в режим «Блоки» [v] и выберите блок.")
            return

        def _on_confirm(ok: bool) -> None:
            if not ok:
                return
            calendar_service.delete_block(b["id"])
            self.notify_ok("Блок удалён.")
            self.refresh_data()
            self.sync_app_chrome()

        self.app.push_screen(ConfirmModal("Удалить блок", f"Удалить блок «{b['title']}»?"), _on_confirm)

    def _manage_google(self) -> None:
        g = (self._state.get("schedule") or {}).get("google") or {}
        if g.get("connected"):
            def _on_confirm(ok: bool) -> None:
                if ok:
                    self._google_disconnect_worker()

            self.app.push_screen(
                ConfirmModal(
                    "Google Calendar подключён",
                    "Отключить подписку Google Calendar iCal? Локальные блоки сохранятся.",
                    confirm_label="Отключить",
                ),
                _on_confirm,
            )
            return

        fields = [
            FieldSpec(
                "feed_url",
                "Секретный адрес Google Calendar в формате iCal (.ics)",
                placeholder="https://calendar.google.com/calendar/ical/.../basic.ics",
            )
        ]

        def _on_submit(data: dict | None) -> None:
            if not data:
                return
            self._google_connect_worker(str(data["feed_url"]))

        self.app.push_screen(FormModal("Подключить Google Calendar (iCal)", fields, "Подключить"), _on_submit)

    @work(thread=True)
    def _google_connect_worker(self, url: str) -> None:
        try:
            calendar_service.connect_google_feed(url)
            self.app.call_from_thread(self._after_google, True, "Google Calendar подключён.")
        except ServiceError as exc:
            self.app.call_from_thread(self._after_google, False, str(exc))

    @work(thread=True)
    def _google_sync_worker(self) -> None:
        try:
            calendar_service.sync_google_feed(force=True)
            self.app.call_from_thread(self._after_google, True, "Расписание Google Calendar обновлено.")
        except ServiceError as exc:
            self.app.call_from_thread(self._after_google, False, str(exc))

    @work(thread=True)
    def _google_disconnect_worker(self) -> None:
        try:
            calendar_service.disconnect_google_feed()
            self.app.call_from_thread(self._after_google, True, "Google Calendar отключён.")
        except ServiceError as exc:
            self.app.call_from_thread(self._after_google, False, str(exc))

    def _after_google(self, ok: bool, msg: str) -> None:
        if ok:
            self.notify_ok(msg)
        else:
            self.notify_err(msg)
        self.refresh_data()
        self.sync_app_chrome()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "cal-toggle-mode":
            self._mode = "blocks" if self._mode == "agenda" else "agenda"
            self.refresh_data()
        elif bid == "cal-add":
            self._add_block()
        elif bid == "cal-edit":
            self._edit_block()
        elif bid == "cal-del":
            self._delete_block()
        elif bid == "cal-google":
            self._manage_google()
        elif bid == "cal-sync":
            self._google_sync_worker()
        elif bid == "cal-prev":
            self._week = self._state.get("previous_week")
            self.refresh_data()
        elif bid == "cal-next":
            self._week = self._state.get("next_week")
            self.refresh_data()

    def handle_view_key(self, key: str) -> bool:
        if key == "v":
            self._mode = "blocks" if self._mode == "agenda" else "agenda"
            self.refresh_data()
            return True
        if key == "a":
            self._add_block()
            return True
        if key == "e":
            self._edit_block()
            return True
        if key == "d":
            self._delete_block()
            return True
        if key == "c":
            self._manage_google()
            return True
        if key == "r":
            g = (self._state.get("schedule") or {}).get("google") or {}
            if g.get("connected"):
                self._google_sync_worker()
            else:
                self.refresh_data()
                self.notify_ok("Календарь обновлён.")
            return True
        if key == "left_square_bracket":
            self._week = self._state.get("previous_week")
            self.refresh_data()
            return True
        if key == "right_square_bracket":
            self._week = self._state.get("next_week")
            self.refresh_data()
            return True
        return False
