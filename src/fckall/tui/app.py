# -*- coding: utf-8 -*-
"""Главный shell Textual-приложения «F#CK ALL — Супер-дисциплина»."""

from datetime import datetime

from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container
from textual.widgets import Input, Static, TextArea

from fckall.core import models
from fckall.services import dashboard as dashboard_service
from fckall.services import settings as settings_service
from fckall.tui.navigation import GROUPS, SECTION_BY_ID, sections_in_group
from fckall.tui.screens.help import HelpScreen
from fckall.tui.screens.palette import SectionPaletteScreen
from fckall.tui.screens.splash import SplashScreen
from fckall.tui.symbols import get_symbols
from fckall.tui.theme import THEMES, resolve_theme_name
from fckall.tui.views.base import BaseSectionView
from fckall.tui.widgets.footer_bar import FooterBar
from fckall.tui.widgets.top_bar import TopBar


class PlaceholderSectionView(BaseSectionView):
    """Временная заглушка до подключения конкретного представления раздела."""

    def __init__(self, section_id: str, title: str):
        super().__init__()
        self.SECTION_ID = section_id
        self._title = title

    def compose(self) -> ComposeResult:
        yield Static(f"{self._title}", classes="section-header")
        yield Static("Раздел инициализирован в каркасе навигации.", classes="muted")


def _load_view_registry() -> dict[str, type[BaseSectionView]]:
    """Динамически подключает реализованные представления разделов."""
    registry: dict[str, type[BaseSectionView]] = {}
    mapping = [
        ("dashboard", "fckall.tui.views.dashboard", "DashboardView"),
        ("tracker", "fckall.tui.views.tracker", "TrackerView"),
        ("calendar", "fckall.tui.views.calendar", "CalendarView"),
        ("anki", "fckall.tui.views.anki", "AnkiView"),
        ("goals", "fckall.tui.views.goals", "GoalsView"),
        ("if_then", "fckall.tui.views.if_then", "IfThenView"),
        ("ritual", "fckall.tui.views.ritual", "RitualView"),
        ("implementation", "fckall.tui.views.implementation", "ImplementationView"),
        ("weekly_review", "fckall.tui.views.weekly_review", "WeeklyReviewView"),
        ("skip_protocol", "fckall.tui.views.skip_protocol", "SkipProtocolView"),
        ("markers", "fckall.tui.views.markers", "MarkersView"),
        ("energy", "fckall.tui.views.energy", "EnergyView"),
        ("protection", "fckall.tui.views.protection", "ProtectionView"),
        ("report", "fckall.tui.views.report", "ReportView"),
        ("guide", "fckall.tui.views.guide", "GuideView"),
        ("import_export", "fckall.tui.views.import_export", "ImportExportView"),
        ("settings", "fckall.tui.views.settings", "SettingsView"),
    ]
    for sec_id, mod_name, cls_name in mapping:
        try:
            mod = __import__(mod_name, fromlist=[cls_name])
            registry[sec_id] = getattr(mod, cls_name)
        except ImportError:
            pass
    return registry


class FckAllTUI(App):
    """Самостоятельное полноэкранное TUI-приложение «F#CK ALL — Супер-дисциплина»."""

    CSS_PATH = "styles.tcss"
    TITLE = "F#CK ALL — Супер-дисциплина"

    BINDINGS = [
        Binding("f1", "select_group('daily')", "Ежедневно", show=False),
        Binding("f2", "select_group('system')", "Система", show=False),
        Binding("f3", "select_group('analysis')", "Анализ", show=False),
        Binding("f4", "select_group('tools')", "Данные", show=False),
        Binding("alt+1", "select_group('daily')", "Ежедневно", show=False),
        Binding("alt+2", "select_group('system')", "Система", show=False),
        Binding("alt+3", "select_group('analysis')", "Анализ", show=False),
        Binding("alt+4", "select_group('tools')", "Данные", show=False),
        Binding("ctrl+left", "prev_group", "Пред. группа", show=False),
        Binding("ctrl+right", "next_group", "След. группа", show=False),
        Binding("question_mark", "open_help_key", "Справка", show=False),
        Binding("ctrl+q", "quit_app", "Выход", show=False),
    ]

    def __init__(
        self,
        *,
        db_path: str | None = None,
        no_color: bool = False,
        ascii_mode: bool = False,
        no_splash: bool = False,
    ):
        super().__init__()
        self.db_path = db_path or models.DB_PATH
        self.no_color = no_color
        self.ascii_mode = ascii_mode
        self.no_splash = no_splash
        self.symbols = get_symbols(ascii_mode)
        self.active_section_id = "dashboard"
        self._group_last_section: dict[str, str] = {
            g.id: sections_in_group(g.id)[0].id for g in GROUPS
        }
        self._view_registry = _load_view_registry()
        self._current_view: BaseSectionView | None = None
        self._dismissed_reminder_key: str = ""

    def compose(self) -> ComposeResult:
        yield TopBar(ascii_mode=self.ascii_mode)
        yield Static("", id="reminder-banner")
        yield Container(id="workspace")
        yield FooterBar(ascii_mode=self.ascii_mode)

    def on_mount(self) -> None:
        for theme in THEMES.values():
            self.register_theme(theme)
        self.apply_configured_theme()
        self._update_compact_class()
        self.switch_section("dashboard")
        self.set_interval(15.0, self._check_reminders)
        self._check_reminders()
        if not self.no_splash:
            self.push_screen(SplashScreen(self.db_path))

    def apply_configured_theme(self) -> None:
        s = settings_service.get_settings()
        self.theme = resolve_theme_name(s.get("theme", "dark"), no_color=self.no_color)

    def _update_compact_class(self) -> None:
        compact = self.size.width < 92 or self.size.height <= 26
        self.screen.set_class(compact, "compact")

    def on_resize(self, event: events.Resize) -> None:
        self._update_compact_class()
        self.refresh_chrome()

    def _is_typing(self) -> bool:
        return isinstance(self.focused, (Input, TextArea))

    def on_key(self, event: events.Key) -> None:
        # Не перехватываем клавиши, если открыт модальный экран
        if len(self.screen_stack) > 1:
            return
        if self._is_typing():
            return

        key = event.key
        if key == "g":
            event.stop()
            self.action_open_palette()
            return
        if key == "q":
            event.stop()
            self.action_quit_app()
            return
        if key == "r":
            event.stop()
            if self._current_view is not None:
                if not self._current_view.handle_view_key("r"):
                    self._current_view.refresh_data()
                    self.refresh_chrome()
                    self.notify("Данные обновлены.", severity="information")
            return

        # Передаём контекстную клавишу активному представлению
        if self._current_view is not None and self._current_view.handle_view_key(key):
            event.stop()
            return

        # Цифры 1..6 переключают разделы текущей группы (если экран сам их не забрал, как Anki 1..4)
        if key in ("1", "2", "3", "4", "5", "6"):
            sec = SECTION_BY_ID[self.active_section_id]
            group_secs = sections_in_group(sec.group_id)
            idx = int(key) - 1
            if 0 <= idx < len(group_secs):
                event.stop()
                self.switch_section(group_secs[idx].id)

    def switch_section(self, section_id: str) -> None:
        if section_id not in SECTION_BY_ID:
            return
        sec = SECTION_BY_ID[section_id]
        self.active_section_id = section_id
        self._group_last_section[sec.group_id] = section_id

        workspace = self.query_one("#workspace", Container)
        workspace.remove_children()

        view_cls = self._view_registry.get(section_id)
        if view_cls is not None:
            view = view_cls()
        else:
            view = PlaceholderSectionView(section_id, sec.title)

        self._current_view = view
        workspace.mount(view)
        self.call_after_refresh(self._after_view_mounted, view)

    def _after_view_mounted(self, view: BaseSectionView) -> None:
        if view is self._current_view and view.is_mounted:
            view.refresh_data()
            self.refresh_chrome()

    def refresh_chrome(self) -> None:
        try:
            badges = dashboard_service.get_nav_badges()
        except Exception:
            badges = {}
        compact = self.size.width < 92
        self.query_one(TopBar).update_state(self.active_section_id, badges, compact=compact)
        hints = self._current_view.FOOTER_HINTS if self._current_view else []
        self.query_one(FooterBar).set_hints(hints)

    def action_select_group(self, group_id: str) -> None:
        if len(self.screen_stack) > 1:
            return
        target = self._group_last_section.get(group_id)
        if not target:
            secs = sections_in_group(group_id)
            target = secs[0].id if secs else "dashboard"
        self.switch_section(target)

    def action_prev_group(self) -> None:
        if len(self.screen_stack) > 1:
            return
        cur_grp = SECTION_BY_ID[self.active_section_id].group_id
        ids = [g.id for g in GROUPS]
        idx = (ids.index(cur_grp) - 1) % len(ids)
        self.action_select_group(ids[idx])

    def action_next_group(self) -> None:
        if len(self.screen_stack) > 1:
            return
        cur_grp = SECTION_BY_ID[self.active_section_id].group_id
        ids = [g.id for g in GROUPS]
        idx = (ids.index(cur_grp) + 1) % len(ids)
        self.action_select_group(ids[idx])

    def action_open_palette(self) -> None:
        def _on_pick(sec_id: str | None) -> None:
            if sec_id:
                self.switch_section(sec_id)

        self.push_screen(SectionPaletteScreen(self.active_section_id), _on_pick)

    def action_open_help_key(self) -> None:
        if len(self.screen_stack) > 1 or self._is_typing():
            return
        self.action_open_help()

    def action_open_help(self) -> None:
        self.push_screen(HelpScreen())

    def action_quit_app(self) -> None:
        self.exit()

    def _check_reminders(self) -> None:
        """Показывает мягкий баннер в момент утреннего/вечернего напоминания."""
        try:
            s = settings_service.get_settings()
        except Exception:
            return
        now_hm = datetime.now().strftime("%H:%M")
        banner = self.query_one("#reminder-banner", Static)
        msg = ""
        key = ""
        if s.get("morning_reminder") and now_hm == s["morning_reminder"]:
            key = f"morning:{models.today_str()}:{now_hm}"
            msg = "НАПОМИНАНИЕ (УТРО): внесите сон/пульс в «Восстановлении» и проверьте блоки дня."
        elif s.get("evening_reminder") and now_hm == s["evening_reminder"]:
            key = f"evening:{models.today_str()}:{now_hm}"
            msg = "НАПОМИНАНИЕ (ВЕЧЕР): повторите карточки Anki и зафиксируйте сухой факт дня в «Отчёте»."

        if msg and key != self._dismissed_reminder_key:
            banner.update(msg)
            banner.add_class("visible")
        else:
            banner.remove_class("visible")
