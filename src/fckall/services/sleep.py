# -*- coding: utf-8 -*-
"""Режим сна: дневник, стабилизация подъёма и необязательное окно сна.

Модуль пишет только в таблицы sleep_* и не вызывает сервисы привычек,
плана, Anki или дневного отчёта. Его данные не участвуют в их расчётах.
"""

import json
from datetime import date, datetime

from fckall.core import models, sleep as calc
from fckall.services.errors import ValidationError

SCREENING_FLAGS = (
    ("breathing", "Храп с остановками дыхания или подозрение на апноэ"),
    ("sleep_attacks", "Приступы сна или внезапная непреодолимая сонливость"),
    ("drowsy_driving", "Засыпаю или почти засыпаю за рулём"),
    ("bipolar", "Биполярное расстройство"),
    ("epilepsy", "Эпилепсия"),
    ("pregnancy", "Беременность"),
    ("heart", "Нестабильное состояние сердца или давления"),
    ("depression", "Тяжёлая депрессия или кризисное состояние"),
    ("shift_work", "Сменный график или ночные смены"),
)
FLAG_KEYS = {key for key, _ in SCREENING_FLAGS}
FLAG_LABELS = dict(SCREENING_FLAGS)


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _profile():
    models.execute(
        "INSERT OR IGNORE INTO sleep_profile "
        "(id, target_wake_time, target_sleep_minutes, window_mode) "
        "VALUES (1, '07:00', 480, 'stabilize')"
    )
    return models.query_one("SELECT * FROM sleep_profile WHERE id = 1")


def _screening():
    row = models.query_one("SELECT * FROM sleep_screening WHERE id = 1")
    if not row:
        return {"flags": [], "acknowledged": False, "updated_at": ""}
    try:
        flags = [flag for flag in json.loads(row["red_flags"] or "[]") if flag in FLAG_KEYS]
    except (ValueError, TypeError):
        flags = []
    return {"flags": flags, "acknowledged": bool(row["acknowledged"]),
            "updated_at": row["updated_at"] or ""}


def entries(limit=120):
    return models.query(
        "SELECT * FROM sleep_diary ORDER BY wake_date DESC LIMIT ?", (limit,)
    )


def get_state(reference=None):
    today = str(reference or models.today_str())
    profile = _profile()
    rows = models.query(
        "SELECT * FROM sleep_diary WHERE wake_date <= ? ORDER BY wake_date",
        (today,),
    )
    recent = list(reversed(rows[-60:]))
    summary = calc.seven_day_summary(rows, today)
    screening = _screening()
    window_min = (profile["window_tib_min"]
                  if profile["window_mode"] == "window" and profile["window_tib_min"]
                  else profile["target_sleep_minutes"])
    plan = calc.schedule(profile["target_wake_time"], window_min)
    today_entry = next((row for row in rows if row["wake_date"] == today), None)

    suggestion = None
    if profile["window_mode"] == "stabilize":
        eligible = (
            len(rows) >= 14 and screening["acknowledged"] and not screening["flags"]
        )
        suggestion = {"kind": "start", "available": eligible,
                      "text": ("Можно перейти к окну сна." if eligible else
                               "Пока доступна только стабилизация подъёма: нужны 14 ночей, "
                               "скрининг и подтверждение.")}
    elif profile["window_started_date"]:
        window_rows = [r for r in rows if r["wake_date"] > profile["window_started_date"]]
        _new, reason = calc.review_window(window_rows, profile["window_tib_min"] or 360)
        suggestion = {"kind": "review", "available": len(window_rows) >= 6,
                      "text": reason, "nights": len(window_rows)}

    due_review = False
    if profile["window_mode"] == "window" and profile["window_started_date"]:
        try:
            elapsed = (date.fromisoformat(today)
                       - date.fromisoformat(profile["window_started_date"])).days
            due_review = elapsed >= 7 and suggestion and suggestion.get("available")
        except ValueError:
            due_review = False

    return {
        "profile": profile,
        "entries": recent,
        "night_rows": {row["id"]: calc.night_from_row(row) for row in recent},
        "summary": summary,
        "plan": plan,
        "window_min": window_min,
        "screening": screening,
        "screening_flags": SCREENING_FLAGS,
        "suggestion": suggestion,
        "due_review": due_review,
        "today_entry": today_entry,
        "today": today,
    }


def save_profile(target_wake_time, target_sleep_minutes):
    try:
        wake = calc.clock(target_wake_time)
        duration = int(target_sleep_minutes)
    except (ValueError, TypeError) as exc:
        raise ValidationError(f"Настройки не сохранены: {exc}.") from exc
    if not 420 <= duration <= 600:
        raise ValidationError("Целевая продолжительность сна — от 7 до 10 часов.")
    _profile()
    models.execute(
        "UPDATE sleep_profile SET target_wake_time = ?, target_sleep_minutes = ?, "
        "updated_at = ? WHERE id = 1",
        (calc.clock_text(wake), duration, _now()),
    )


def save_entry(wake_date, bed_time, wake_time, latency_min, night_wake_min,
               sleepiness=None, caffeine_time="", alcohol=False, note=""):
    today = models.today_str()
    try:
        day = date.fromisoformat(str(wake_date))
    except (ValueError, TypeError) as exc:
        raise ValidationError("Дата подъёма указана неверно.") from exc
    if day > date.fromisoformat(today):
        raise ValidationError("Нельзя записать ночь, которая ещё не закончилась.")
    try:
        value = calc.night(day, bed_time, wake_time, latency_min, night_wake_min)
    except ValueError as exc:
        raise ValidationError(f"Ночь не сохранена: {exc}.") from exc

    sleepy = None
    if str(sleepiness or "").strip() != "":
        try:
            sleepy = int(sleepiness)
        except (ValueError, TypeError) as exc:
            raise ValidationError("Сонливость указывается числом от 1 до 5.") from exc
        if not 1 <= sleepy <= 5:
            raise ValidationError("Сонливость указывается числом от 1 до 5.")
    caffeine = ""
    if str(caffeine_time or "").strip():
        try:
            caffeine = calc.clock_text(calc.clock(caffeine_time))
        except ValueError as exc:
            raise ValidationError(f"Время кофеина: {exc}.") from exc
    if len(str(note or "")) > 500:
        raise ValidationError("Заметка длиннее 500 символов не сохраняется.")

    models.execute(
        "INSERT INTO sleep_diary (wake_date, bed_time, wake_time, sleep_latency_min, "
        "night_wake_min, sleepiness, caffeine_time, alcohol, note, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(wake_date) DO UPDATE SET bed_time=excluded.bed_time, "
        "wake_time=excluded.wake_time, sleep_latency_min=excluded.sleep_latency_min, "
        "night_wake_min=excluded.night_wake_min, sleepiness=excluded.sleepiness, "
        "caffeine_time=excluded.caffeine_time, alcohol=excluded.alcohol, note=excluded.note",
        (value["wake_date"], calc.clock_text(calc.clock(bed_time)),
         calc.clock_text(calc.clock(wake_time)), int(latency_min), int(night_wake_min),
         sleepy, caffeine, 1 if alcohol else 0, str(note or "").strip()[:500], _now()),
    )
    return value


def delete_entry(entry_id):
    models.execute("DELETE FROM sleep_diary WHERE id = ?", (entry_id,))


def save_screening(flags, acknowledged):
    chosen = [flag for flag in flags if flag in FLAG_KEYS]
    _profile()
    models.execute(
        "INSERT INTO sleep_screening (id, red_flags, acknowledged, updated_at) "
        "VALUES (1, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET red_flags=excluded.red_flags, "
        "acknowledged=excluded.acknowledged, updated_at=excluded.updated_at",
        (json.dumps(chosen, ensure_ascii=False), 1 if acknowledged else 0, _now()),
    )


def _window_ready():
    screening = _screening()
    if screening["flags"]:
        raise ValidationError(
            "Окно сна не сокращается при отмеченных состояниях: обсудите режим сна с врачом."
        )
    if not screening["acknowledged"]:
        raise ValidationError("Сначала подтвердите, что приложение не заменяет лечение и диагноз.")
    return screening


def start_window():
    _window_ready()
    today = models.today_str()
    rows = models.query(
        "SELECT * FROM sleep_diary WHERE wake_date <= ? ORDER BY wake_date", (today,)
    )
    try:
        tib = calc.initial_window(rows)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    _profile()
    models.execute(
        "UPDATE sleep_profile SET window_mode='window', window_tib_min=?, "
        "window_started_date=?, updated_at=? WHERE id=1",
        (tib, today, _now()),
    )
    return tib


def apply_window_review():
    _window_ready()
    profile = _profile()
    if profile["window_mode"] != "window" or not profile["window_started_date"]:
        raise ValidationError("Сначала начните окно сна.")
    today = models.today_str()
    rows = models.query(
        "SELECT * FROM sleep_diary WHERE wake_date > ? AND wake_date <= ? ORDER BY wake_date",
        (profile["window_started_date"], today),
    )
    new_tib, reason = calc.review_window(rows, profile["window_tib_min"] or calc.MIN_WINDOW_MIN)
    if len(rows) < 6:
        raise ValidationError("Для пересмотра нужно минимум 6 заполненных ночей после старта или прошлого изменения.")
    models.execute(
        "UPDATE sleep_profile SET window_tib_min=?, window_started_date=?, updated_at=? WHERE id=1",
        (new_tib, today, _now()),
    )
    return new_tib, reason


def stop_window():
    _profile()
    models.execute(
        "UPDATE sleep_profile SET window_mode='stabilize', window_tib_min=NULL, "
        "window_started_date='', updated_at=? WHERE id=1", (_now(),)
    )
