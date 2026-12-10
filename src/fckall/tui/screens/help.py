# -*- coding: utf-8 -*-
"""Экран справки по горячим клавишам (вызов по `?`)."""

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Static

HELP_TEXT = """
ГЛОБАЛЬНАЯ НАВИГАЦИЯ
  F1 / Alt+1          Группа 1: Ежедневно (Сегодня, Трекер, Календарь, Anki)
  F2 / Alt+2          Группа 2: Система (Цели, Если-то, Ритуал, Внедрение)
  F3 / Alt+3          Группа 3: Анализ (Обзор, Пропуск, Восст., Энергия, Контур, Отчёт)
  F4 / Alt+4          Группа 4: Данные (Методичка, Импорт/экспорт, Настройки)
  1 .. 6              Перейти к разделу №1..6 внутри текущей группы (вне полей ввода)
  Ctrl+Left / Right   Предыдущая / следующая группа
  g                   Палитра всех 17 разделов с мгновенным поиском
  r                   Обновить данные текущего экрана
  ?                   Открыть / закрыть эту справку
  Esc                 Закрыть диалог или отменить действие
  q / Ctrl+Q          Безопасный выход (с WAL checkpoint)

ОБЩИЕ КЛАВИШИ В РАЗДЕЛАХ
  ↑ / ↓ / j / k       Навигация по строкам таблиц и списков
  a                   Добавить запись (привычку, цель, блок, карточку, шаг, замер)
  e                   Редактировать выбранную запись / форму
  d                   Удалить выбранную запись (с подтверждением)
  p                   Пауза / активация (цели, привычки)
  Space / Enter       Основное действие (✔, показать ответ Anki, переключить чекбокс)
  x                   Отметить пропуск ✘ (с обязательной причиной)
  [ / ]               Предыдущая / следующая неделя (Календарь, Недельный обзор)

СПЕЦИАЛЬНЫЕ РЕЖИМЫ
  Сегодня: s          Запуск режима выполнения / Сессии (ритуал + минимум + таймер)
  Anki: Space, 1..4   Показать ответ, оценить (1 Снова, 2 Трудно, 3 Хорошо, 4 Легко)
  Протокол пропуска:b Дыхательный таймер 4с вдох / 6с выдох (3–5 циклов)
""".strip()


class HelpScreen(ModalScreen[None]):
    """Справка по всем горячим клавишам TUI."""

    BINDINGS = [
        Binding("escape", "close", "Закрыть"),
        Binding("question_mark", "close", "Закрыть"),
        Binding("q", "close", "Закрыть"),
    ]

    def on_mount(self) -> None:
        self.query_one("#help-close", Button).focus()

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-card"):
            yield Static("СПРАВКА ПО ГОРЯЧИМ КЛАВИШАМ — F#CK ALL TUI", classes="modal-title")
            with VerticalScroll():
                yield Static(HELP_TEXT)
            with Vertical(classes="modal-actions"):
                yield Button("Закрыть [Esc]", id="help-close", classes="primary-btn")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "help-close":
            self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)
