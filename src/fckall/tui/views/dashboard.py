# -*- coding: utf-8 -*-
"""Экран 1: Сегодня (Дашборд, KPI, быстрые отметки, сессия, расписание, отчёт)."""

from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DataTable, Static

from fckall.core import models
from fckall.services import calendar as calendar_service
from fckall.services import dashboard as dashboard_service
from fckall.services import habits as habits_service
from fckall.services.errors import ServiceError
from fckall.tui.modals.mark import MarkHabitModal
from fckall.tui.modals.session import SessionModal
from fckall.tui.views.base import BaseSectionView


class DashboardView(BaseSectionView):
    SECTION_ID = "dashboard"
    FOOTER_HINTS = [
        ("Space", "✔ Привычка"),
        ("x", "✘ Причина"),
        ("s", "Сессия"),
        ("r", "Обновить/Sync"),
    ]

    def __init__(self):
        super().__init__()
        self._state: dict = {}
        self._habit_ids: list[int] = []

    def compose(self) -> ComposeResult:
        yield Static("", id="dash-header", classes="section-header")
        yield Static("", id="dash-alerts", classes="panel-box")
        with Horizontal(classes="kpi-row"):
            yield Static("", id="kpi-1", classes="kpi-card")
            yield Static("", id="kpi-2", classes="kpi-card")
            yield Static("", id="kpi-3", classes="kpi-card")
            yield Static("", id="kpi-4", classes="kpi-card")
        with Horizontal(classes="toolbar"):
            yield Button("Сессия [s]", id="btn-session", classes="primary-btn")
            yield Button("✔ Отметить [Space]", id="btn-mark-ok")
            yield Button("✘ Пропуск [x]", id="btn-mark-miss")
            yield Button("Sync Google [r]", id="btn-sync-gcal")
        with Horizontal(classes="two-col"):
            with Vertical(classes="col-left"):
                yield Static("Привычки на сегодня", classes="panel-box-title")
                yield DataTable(id="dash-habits-table", cursor_type="row")
            with Vertical(classes="col-right"):
                yield Static("Расписание дня и отчёт", classes="panel-box-title")
                yield Static("", id="dash-schedule", classes="panel-box")
                yield Static("", id="dash-report", classes="panel-box")

    def on_mount(self) -> None:
        table = self.query_one("#dash-habits-table", DataTable)
        table.add_columns("Статус", "Привычка", "Цель / минимум")
        self.set_interval(60.0, self.refresh_data)
        self.refresh_data()

    def refresh_data(self) -> None:
        state = dashboard_service.get_dashboard_state()
        self._state = state
        sym = self.sym

        phase = state["phase"]["title"]
        self.query_one("#dash-header", Static).update(
            f"СЕГОДНЯ: {state['date_label']}  {sym.sep}  {phase}"
        )

        # Блок предупреждений: онбординг, стоп-сигналы, незакрытые возвраты
        alert_lines: list[str] = []
        flags = state["starter_flags"]
        if not all(flags.values()):
            missing = []
            if not flags["goals"]:
                missing.append("1) цель A")
            if not flags["blocks"]:
                missing.append("2) блок в календаре")
            if not flags["habits"]:
                missing.append("3) привычка в трекере")
            alert_lines.append(f"Онбординг (осталось): {', '.join(missing)}")

        signals = state["criteria"]["signals"]
        if signals:
            alert_lines.append(f"{sym.warn} СТОП-СИГНАЛЫ ({len(signals)}): " + "; ".join(signals[:3]))

        reminders = state["reminders"]
        if reminders:
            alert_lines.append(
                f"{sym.warn} Незакрытые возвраты после пропуска: {len(reminders)} (откройте «Протокол пропуска»)"
            )

        alerts_box = self.query_one("#dash-alerts", Static)
        if alert_lines:
            alerts_box.update("\n".join(alert_lines))
            alerts_box.styles.display = "block"
        else:
            alerts_box.styles.display = "none"

        # 4 KPI
        dyn = state["dynamics"]
        d7 = f"{dyn['d7']['percent']}%" if dyn["d7"]["percent"] is not None else "—"
        d30 = f"{dyn['d30']['percent']}%" if dyn["d30"]["percent"] is not None else "—"
        d90 = f"{dyn['d90']['percent']}%" if dyn["d90"]["percent"] is not None else "—"
        self.query_one("#kpi-1", Static).update(
            f"Динамика 7/30/90\n{d7} / {d30} / {d90}"
        )

        crit = state["criteria"]
        wpct = f"{crit['percent']}%" if crit["percent"] is not None else "—"
        delta = ""
        if crit["delta"] is not None:
            delta = f" ({crit['delta']:+g}%)"
        self.query_one("#kpi-2", Static).update(
            f"Неделя ({crit['done']}/{crit['total']})\n{wpct}{delta}"
        )

        today_pct = f"{state['today_pct']}%" if state["today_pct"] is not None else "—"
        self.query_one("#kpi-3", Static).update(
            f"Ритм дня\n{today_pct} ({state['habit_done']} {sym.ok}, {state['habit_open']} откр.)"
        )

        anki_s = state["anki_summary"]
        self.query_one("#kpi-4", Static).update(
            f"Карточки Anki\nГотово: {anki_s['ready']} | Колод: {anki_s['decks']}"
        )

        # Таблица привычек дня
        table = self.query_one("#dash-habits-table", DataTable)
        prev_row = table.cursor_row
        table.clear()
        self._habit_ids = []
        for h in state["habits"]:
            if h["mark"] == 1:
                st = sym.ok
            elif h["mark"] == 0:
                st = f"{sym.miss} {h['reason'][:12]}"
            else:
                st = sym.empty
            meta = ""
            if h["goal_name"]:
                meta = f"[{h['goal_rank']}] {h['goal_name']}"
            if h["goal_minimum"]:
                meta += f" (мин: {h['goal_minimum']})"
            table.add_row(st, h["name"], meta or "—")
            self._habit_ids.append(h["id"])
        if self._habit_ids:
            table.move_cursor(row=min(prev_row, len(self._habit_ids) - 1))
            if self.app.focused is None or isinstance(self.app.focused, Button):
                table.focus()

        # Расписание дня
        sched = state["schedule"]
        sched_lines: list[str] = []
        days_list = sched.get("days", [])
        if days_list:
            d0 = days_list[0]
            for item in d0.get("all_day", []):
                sched_lines.append(f"[G] весь день  {item.get('title', '')}")
            for item in d0.get("rows", []):
                src = "G" if item.get("source") == "google" else item.get("priority", "B")
                tstr = f"{item['label']}–{item['until']}" if item.get("until") else item.get("label", "")
                conflict = f" {sym.warn}конфликт" if item.get("conflict") else ""
                sched_lines.append(f"[{src}] {tstr}  {item.get('title', '')}{conflict}")
        if not sched_lines:
            sched_lines.append("На сегодня блоков и событий нет.")
        g_status = sched.get("google") or {}
        if g_status.get("connected"):
            sched_lines.append(f"\nGoogle Calendar: подключён (обн.: {g_status.get('synced_label') or '—'})")
        self.query_one("#dash-schedule", Static).update("\n".join(sched_lines))

        # Отчёт дня и восстановление
        rep = state["today_report"]
        rep_str = (
            f"Отчёт дня: {sym.ok if rep['mark'] else sym.miss}"
            if rep
            else "Отчёт дня: не зафиксирован (раздел «Отчёт без оценки»)"
        )
        latest = state["latest"]
        rec_str = (
            f"Последний маркер ({latest['date']}): сон {latest['sleep_hours'] or '—'}ч, "
            f"пульс {latest['resting_pulse'] or '—'}, самоч. {latest['wellbeing'] or '—'}/5"
            if latest
            else "Маркеры восстановления: нет записей"
        )
        rhythm = state.get('rhythm')
        if rhythm and rhythm['active']:
            plan = rhythm['plan']
            rec_str += f" · План сна {plan['bed']} → {plan['wake']}"
        self.query_one("#dash-report", Static).update(f"{rep_str}\n{rec_str}")

    def _selected_habit(self):
        if not self._habit_ids:
            return None
        table = self.query_one("#dash-habits-table", DataTable)
        idx = table.cursor_row
        if 0 <= idx < len(self._habit_ids):
            hid = self._habit_ids[idx]
            for h in self._state.get("habits", []):
                if h["id"] == hid:
                    return h
        return None

    def _mark_selected_ok(self) -> None:
        h = self._selected_habit()
        if not h:
            self.notify_err("Нет выбранной привычки.")
            return
        try:
            habits_service.set_habit_mark(h["id"], models.today_str(), 1)
        except ServiceError as exc:
            self.notify_err(str(exc))
            return
        self.notify_ok(f"{h['name']}: отмечено {self.sym.ok}")
        self.refresh_data()
        self.sync_app_chrome()

    def _mark_selected_miss(self) -> None:
        h = self._selected_habit()
        if not h:
            self.notify_err("Нет выбранной привычки.")
            return

        def _on_done(res: dict | None) -> None:
            if not res:
                return
            try:
                habits_service.set_habit_mark(
                    h["id"], models.today_str(), int(res["mark"]), str(res["reason"])
                )
            except ServiceError as exc:
                self.notify_err(str(exc))
                return
            self.notify_ok(f"{h['name']}: отметка сохранена.")
            self.refresh_data()
            self.sync_app_chrome()

        self.app.push_screen(
            MarkHabitModal(h["name"], models.today_str(), default_mark=0, current_reason=h["reason"] or ""),
            _on_done,
        )

    def _open_session(self) -> None:
        def _on_close(marked: bool) -> None:
            if marked:
                self.refresh_data()
                self.sync_app_chrome()

        self.app.push_screen(
            SessionModal(self._state.get("habits", []), self._state.get("ritual_map", {})),
            _on_close,
        )

    @work(thread=True)
    def _sync_google_worker(self) -> None:
        # Каждое SQLite-соединение создаётся и закрывается внутри рабочего потока
        try:
            calendar_service.sync_google_feed(force=True)
            self.app.call_from_thread(self._after_sync, True, "Google Calendar синхронизирован.")
        except ServiceError as exc:
            self.app.call_from_thread(self._after_sync, False, str(exc))

    def _after_sync(self, ok: bool, msg: str) -> None:
        if ok:
            self.notify_ok(msg)
        else:
            self.notify_err(msg)
        self.refresh_data()
        self.sync_app_chrome()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "btn-session":
            self._open_session()
        elif bid == "btn-mark-ok":
            self._mark_selected_ok()
        elif bid == "btn-mark-miss":
            self._mark_selected_miss()
        elif bid == "btn-sync-gcal":
            self._sync_google_worker()

    def handle_view_key(self, key: str) -> bool:
        if key == "space":
            self._mark_selected_ok()
            return True
        if key == "x":
            self._mark_selected_miss()
            return True
        if key == "s":
            self._open_session()
            return True
        if key == "r":
            sched = self._state.get("schedule") or {}
            if (sched.get("google") or {}).get("connected"):
                self._sync_google_worker()
            else:
                self.refresh_data()
                self.sync_app_chrome()
                self.notify_ok("Данные обновлены.")
            return True
        return False
