# -*- coding: utf-8 -*-
"""Структура навигации: 4 логические группы и все 17 разделов оригинала."""

from dataclasses import dataclass


@dataclass(frozen=True)
class SectionDef:
    id: str
    title: str
    short_title: str
    group_id: str
    description: str
    badge_key: str | None = None


@dataclass(frozen=True)
class GroupDef:
    id: str
    label: str
    short_label: str
    fkey: str
    alt_key: str


GROUPS: tuple[GroupDef, ...] = (
    GroupDef("daily", "Ежедневно", "День", "F1", "Alt+1"),
    GroupDef("system", "Система", "Сист", "F2", "Alt+2"),
    GroupDef("analysis", "Анализ", "Анал", "F3", "Alt+3"),
    GroupDef("tools", "Данные", "Данн", "F4", "Alt+4"),
)

SECTIONS: tuple[SectionDef, ...] = (
    # Группа 1: Ежедневно (4)
    SectionDef("dashboard", "Сегодня", "Сегодня", "daily", "Журнал дня, KPI, сессия, расписание"),
    SectionDef("tracker", "Трекер привычек", "Трекер", "daily", "Матрица привычек за 7 дней, отметки ✔/✘", "open_habits"),
    SectionDef("calendar", "Календарь", "Календ", "daily", "План на 14 дней, недельные блоки и Google Calendar"),
    SectionDef("anki", "Карточки Anki", "Anki", "daily", "Повторение SM-2, колоды и импорт .apkg", "anki_ready"),
    # Группа 2: Система (4)
    SectionDef("goals", "Цели", "Цели", "system", "Ранги A/B/C (лимит <= 2 активных A), нормы и минимумы"),
    SectionDef("if_then", "Планы «если — то»", "Если-то", "system", "Сценарии при препятствиях с привязкой к привычкам"),
    SectionDef("ritual", "Стартовый ритуал", "Ритуал", "system", "Последовательность шагов входа в рабочий блок"),
    SectionDef("implementation", "План внедрения", "Внедр", "system", "Фазы 0–3, задачи внедрения и критерии перехода"),
    # Группа 3: Анализ (6)
    SectionDef("weekly_review", "Недельный обзор", "Обзор", "analysis", "Метрики недели, причины пропусков, правка среды"),
    SectionDef("skip_protocol", "Протокол пропуска", "Пропуск", "analysis", "Дыхательный таймер 4с/6с и фиксация возврата", "active_skips"),
    SectionDef("markers", "Восстановление", "Восст", "analysis", "Сон, пульс покоя, самочувствие и графики", "stop_signals"),
    SectionDef("energy", "Энерго-аудит", "Энергия", "analysis", "Замеры энергии (утро/день/вечер) и пиковые окна"),
    SectionDef("protection", "Защитный контур", "Контур", "analysis", "Потолок нагрузки, стоп-маркеры и тест навязчивости"),
    SectionDef("report", "Отчёт без оценки", "Отчёт", "analysis", "Сухой факт дня ✔/✘ без комментариев"),
    # Группа 4: Справка и данные (3)
    SectionDef("guide", "Как работать", "Метод", "tools", "Методичка: 12 глав практического руководства"),
    SectionDef("import_export", "Импорт / экспорт", "Имп/Экс", "tools", "Excel .xlsx, шаблон и бэкап SQLite .db"),
    SectionDef("settings", "Настройки", "Настр", "tools", "Тема Gruvbox, напоминания, адресат, статус БД"),
)

SECTION_BY_ID: dict[str, SectionDef] = {s.id: s for s in SECTIONS}
GROUP_BY_ID: dict[str, GroupDef] = {g.id: g for g in GROUPS}


def sections_in_group(group_id: str) -> list[SectionDef]:
    return [s for s in SECTIONS if s.group_id == group_id]
