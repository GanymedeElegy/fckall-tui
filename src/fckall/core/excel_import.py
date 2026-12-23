"""Импорт редактируемого шаблона Excel одной транзакцией."""

from contextlib import closing
from datetime import date, datetime

from fckall.core import models


HEADERS = {
    "Цели": ["Цель", "Результат", "Срок", "Чему служит", "Процесс", "Норма",
             "Минимум", "Триггер", "Метрика недели", "Ранг"],
    "Трекер": ["Дата", "Привычка", "Отметка", "Причина"],
    "Маркеры": ["Дата", "Сон (часы)", "Пульс покоя", "Самочувствие (1-5)"],
    "Обзоры": ["Неделя (понедельник)", "Корректировка"],
}


def text(value):
    return "" if value is None else str(value).strip()


def iso_day(value):
    try:
        if isinstance(value, datetime):
            return value.date().isoformat()
        return date.fromisoformat(text(value)).isoformat()
    except ValueError:
        raise ValueError("укажите дату в формате ГГГГ-ММ-ДД") from None


def number(value, title, low, high, integer=False):
    if value in (None, ""):
        return None
    try:
        result = float(text(value).replace(",", "."))
        if low <= result <= high and (not integer or result.is_integer()):
            return int(result) if integer else result
    except (TypeError, ValueError):
        pass
    raise ValueError(f"{title}: {'целое ' if integer else ''}число от {low} до {high}")


def import_goal(conn, row):
    values = [text(cell) for cell in row]
    values[2] = iso_day(row[2]) if values[2] else ""
    values[9] = values[9].upper() or "C"
    if not values[0] or values[9] not in ("A", "B", "C"):
        raise ValueError("нужны название цели и ранг A, B или C")
    if values[9] == "A" and conn.execute(
        "SELECT COUNT(*) FROM goals WHERE rank='A' AND active=1"
    ).fetchone()[0] >= 2:
        raise ValueError("нельзя иметь больше двух активных целей A")
    conn.execute(
        "INSERT INTO goals (goal, result, deadline, serves, process, norm, minimum, "
        "trigger, weekly_metric, rank) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", values,
    )


def import_mark(conn, row):
    day, name, token, reason = iso_day(row[0]), text(row[1]), text(row[2]).lower(), text(row[3])
    if token in ("✔", "✓", "1", "да", "true"):
        mark, reason = 1, ""
    elif token in ("✘", "✗", "0", "нет", "false") and reason and len(reason) <= 500:
        mark = 0
    else:
        raise ValueError("укажите ✔ или ✘; для ✘ нужна причина до 500 символов")
    if not name or day > models.today_str():
        raise ValueError("укажите название привычки и дату не позднее сегодняшней")
    matches = conn.execute("SELECT id FROM habits WHERE name=? LIMIT 2", (name,)).fetchall()
    if len(matches) > 1:
        raise ValueError("найдено несколько привычек с таким названием")
    habit_id = matches[0]["id"] if matches else conn.execute(
        "INSERT INTO habits (name) VALUES (?)", (name,),
    ).lastrowid
    conn.execute(
        "INSERT INTO habit_marks (date, habit_id, mark, reason) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(date, habit_id) DO UPDATE SET mark=excluded.mark, reason=excluded.reason, "
        "done_at=CASE WHEN habit_marks.mark=excluded.mark THEN habit_marks.done_at ELSE '' END",
        (day, habit_id, mark, reason),
    )


def recovery_values(sleep, pulse, wellbeing):
    values = (number(sleep, "Сон", 0, 24), number(pulse, "Пульс", 20, 250, True),
              number(wellbeing, "Самочувствие", 1, 5, True))
    if all(value is None for value in values):
        raise ValueError("заполните хотя бы один маркер")
    return values


def import_marker(conn, row):
    conn.execute(
        "INSERT INTO recovery_markers (date, sleep_hours, resting_pulse, wellbeing) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(date) DO UPDATE SET sleep_hours=CASE WHEN EXISTS "
        "(SELECT 1 FROM sleep_diary WHERE wake_date=excluded.date) THEN sleep_hours ELSE excluded.sleep_hours END, "
        "resting_pulse=excluded.resting_pulse, wellbeing=excluded.wellbeing",
        (iso_day(row[0]), *recovery_values(*row[1:])),
    )


def import_review(conn, row):
    day = iso_day(row[0])
    if date.fromisoformat(day).weekday() != 0 or not "0001-01-15" <= day <= "9999-12-15":
        raise ValueError("дата обзора должна быть понедельником")
    conn.execute(
        "INSERT INTO weekly_reviews (week_start, correction) VALUES (?, ?) "
        "ON CONFLICT(week_start) DO UPDATE SET correction=excluded.correction",
        (day, text(row[1])),
    )


def import_workbook(workbook):
    handlers = {"Цели": import_goal, "Трекер": import_mark,
                "Маркеры": import_marker, "Обзоры": import_review}
    counts = {name: 0 for name in handlers}
    if not handlers.keys() & set(workbook.sheetnames):
        raise ValueError("В книге нет листов из шаблона импорта.")
    with closing(models.get_db()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        for name, handler in handlers.items():
            if name not in workbook.sheetnames:
                continue
            expected = HEADERS[name]
            rows = workbook[name].iter_rows(max_col=len(expected), values_only=True)
            if list(next(rows, ())) != expected:
                raise ValueError(f"Лист «{name}»: заголовки не совпадают с шаблоном.")
            for index, row in enumerate(rows, 2):
                if not any(text(cell) for cell in row):
                    continue
                try:
                    handler(conn, row)
                except ValueError as exc:
                    raise ValueError(f"Лист «{name}», строка {index}: {exc}.") from None
                counts[name] += 1
    return counts
