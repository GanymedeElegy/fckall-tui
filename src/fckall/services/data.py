# -*- coding: utf-8 -*-
"""Доменный сервис импорта/экспорта Excel и согласованного бэкапа SQLite."""

import io
import os

import openpyxl

from fckall.core import excel_import
from fckall.core import models
from fckall.services.errors import ValidationError

GOAL_HEADERS = excel_import.HEADERS["Цели"]


def export_excel_bytes():
    """Формирует BytesIO с .xlsx со всеми данными приложения (без секретов Google)."""
    wb = openpyxl.Workbook()

    # Цели
    ws = wb.active
    ws.title = "Цели"
    ws.append(GOAL_HEADERS)
    for g in models.query("SELECT * FROM goals ORDER BY id"):
        ws.append([
            g["goal"], g["result"], g["deadline"], g["serves"], g["process"],
            g["norm"], g["minimum"], g["trigger"], g["weekly_metric"], g["rank"],
        ])

    # Привычки
    ws = wb.create_sheet("Привычки")
    ws.append(["Привычка", "Цель"])
    for h in models.query("SELECT * FROM habits ORDER BY id"):
        ws.append([h["name"], h["goal_id"] or ""])

    # Трекер
    ws = wb.create_sheet("Трекер")
    ws.append(["Дата", "Привычка", "Отметка", "Причина"])
    marks = models.query(
        "SELECT m.*, h.name AS habit_name FROM habit_marks m "
        "LEFT JOIN habits h ON h.id = m.habit_id ORDER BY m.date"
    )
    for m in marks:
        ws.append([
            m["date"], m["habit_name"] or m["habit_id"],
            "✔" if m["mark"] else "✘", m["reason"],
        ])

    # Маркеры восстановления
    ws = wb.create_sheet("Маркеры")
    ws.append(["Дата", "Сон (часы)", "Пульс покоя", "Самочувствие (1-5)"])
    for m in models.query("SELECT * FROM recovery_markers ORDER BY date"):
        ws.append([m["date"], m["sleep_hours"], m["resting_pulse"], m["wellbeing"]])

    # Обзоры
    ws = wb.create_sheet("Обзоры")
    ws.append(["Неделя (понедельник)", "Корректировка"])
    for r in models.query("SELECT * FROM weekly_reviews ORDER BY week_start"):
        ws.append([r["week_start"], r["correction"]])

    # Календарь
    ws = wb.create_sheet("Календарь")
    ws.append(["День недели (0-6)", "Время", "Длительность", "Место", "Название", "Приоритет"])
    for b in models.query("SELECT * FROM calendar_blocks ORDER BY weekday, time"):
        ws.append([b["weekday"], b["time"], b["duration"], b["place"], b["title"], b["priority"]])

    # Планы «если — то»
    ws = wb.create_sheet("Если-то")
    ws.append(["Условие", "Действие", "Привычка"])
    for p in models.query(
        "SELECT p.*, h.name AS habit_name FROM if_then_plans p "
        "LEFT JOIN habits h ON h.id = p.habit_id ORDER BY p.id"
    ):
        ws.append([p["condition"], p["action"], p["habit_name"] or ""])

    # Энерго-аудит
    ws = wb.create_sheet("Энергия")
    ws.append(["Дата", "Период", "Энергия (1-5)"])
    for e in models.query("SELECT * FROM energy_audit ORDER BY date, period"):
        ws.append([e["date"], e["period"], e["energy"]])

    # Карточки Anki
    ws = wb.create_sheet("Карточки")
    ws.append(["Вопрос", "Ответ"])
    for c in models.query("SELECT * FROM cards ORDER BY id"):
        ws.append([c["question"], c["answer"]])

    # Отчёты
    ws = wb.create_sheet("Отчёты")
    ws.append(["Дата", "Отметка", "Адресат"])
    for r in models.query("SELECT * FROM reports ORDER BY date"):
        ws.append([r["date"], "✔" if r["mark"] else "✘", r["recipient"]])

    # Снимок журнала сохраняет связи и настройки, но не секрет и кеш Google.
    tables = models.query("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    for table in tables:
        name = table["name"]
        if name.startswith("sqlite_") or name in ("google_calendar", "google_events"):
            continue
        sheet = wb.create_sheet(name)
        columns = models.query(f'PRAGMA table_info("{name}")')
        sheet.append([column["name"] for column in columns])
        for row in models.query(f'SELECT * FROM "{name}"'):
            sheet.append(list(row))

    for sheet in wb.worksheets:
        sheet.freeze_panes = "A2"
        for row in sheet.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def template_excel_bytes():
    """Формирует BytesIO с пустым шаблоном .xlsx для импорта."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, headers in excel_import.HEADERS.items():
        sheet = wb.create_sheet(name)
        sheet.append(headers)
        sheet.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def import_excel_bytes(raw_bytes):
    """Атомарно импортирует данные из байтов .xlsx. Возвращает словарь счётчиков."""
    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
    except Exception as exc:
        raise ValidationError("Не удалось прочитать файл. Убедитесь, что это .xlsx.") from exc
    try:
        return excel_import.import_workbook(wb)
    except ValueError as exc:
        raise ValidationError(f"Импорт отменён. {exc}") from exc
    finally:
        wb.close()


def export_excel_file(dest_path):
    abs_path = os.path.abspath(os.path.expanduser(str(dest_path)))
    parent = os.path.dirname(abs_path) or "."
    if not os.path.isdir(parent):
        raise ValidationError(f"Каталог не существует: {parent}")
    buf = export_excel_bytes()
    with open(abs_path, "wb") as fh:
        fh.write(buf.getvalue())
    return abs_path


def template_excel_file(dest_path):
    abs_path = os.path.abspath(os.path.expanduser(str(dest_path)))
    parent = os.path.dirname(abs_path) or "."
    if not os.path.isdir(parent):
        raise ValidationError(f"Каталог не существует: {parent}")
    buf = template_excel_bytes()
    with open(abs_path, "wb") as fh:
        fh.write(buf.getvalue())
    return abs_path


def import_excel_file(src_path):
    abs_path = os.path.abspath(os.path.expanduser(str(src_path)))
    if not os.path.isfile(abs_path):
        raise ValidationError(f"Файл не найден: {abs_path}")
    with open(abs_path, "rb") as fh:
        return import_excel_bytes(fh.read())


def create_db_backup(dest_path):
    """Создаёт согласованную резервную копию активной БД через SQLite Backup API."""
    try:
        return models.backup_database(dest_path)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
