# -*- coding: utf-8 -*-
"""Доменный сервис трекера привычек и отметок ✔/✘."""

from datetime import date, datetime

from fckall.core import models
from fckall.services.errors import NotFoundError, ValidationError


def get_tracker_state():
    habits = models.query(
        "SELECT h.*, g.goal AS goal_name, g.rank AS goal_rank "
        "FROM habits h LEFT JOIN goals g ON g.id = h.goal_id "
        "ORDER BY h.active DESC, h.id"
    )
    days = models.last_days(7)
    marks = models.query(
        "SELECT * FROM habit_marks WHERE date >= ? ORDER BY date",
        (days[0],),
    )
    mark_map = {(m["habit_id"], m["date"]): m for m in marks}
    week_stats = {s["id"]: s for s in models.habit_stats(models.week_start())}
    return {
        "habits": habits,
        "days": days,
        "mark_map": mark_map,
        "week_stats": week_stats,
    }


def create_habit(name, goal_id=None):
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValidationError("Укажите название привычки.")
    with models.transaction() as conn:
        resolved_goal = None
        if goal_id not in (None, ""):
            try:
                gid = int(goal_id)
            except (TypeError, ValueError):
                gid = None
            if gid is not None and conn.execute(
                "SELECT 1 FROM goals WHERE id = ?", (gid,)
            ).fetchone():
                resolved_goal = gid
        cur = conn.execute(
            "INSERT INTO habits (name, goal_id) VALUES (?, ?)",
            (clean_name, resolved_goal),
        )
        return cur.lastrowid


def toggle_habit(habit_id):
    """Переключает active привычки. Возвращает новое состояние (0/1) или None."""
    with models.transaction() as conn:
        habit = conn.execute(
            "SELECT active FROM habits WHERE id = ?", (habit_id,)
        ).fetchone()
        if not habit:
            return None
        new_active = 0 if habit["active"] else 1
        conn.execute("UPDATE habits SET active = ? WHERE id = ?", (new_active, habit_id))
        return new_active


def delete_habit(habit_id):
    with models.transaction() as conn:
        conn.execute("UPDATE if_then_plans SET habit_id = NULL WHERE habit_id = ?", (habit_id,))
        conn.execute("UPDATE skip_protocol SET habit_id = NULL WHERE habit_id = ?", (habit_id,))
        conn.execute("DELETE FROM habit_marks WHERE habit_id = ?", (habit_id,))
        conn.execute("DELETE FROM habits WHERE id = ?", (habit_id,))


def set_habit_mark(habit_id, date_str=None, mark=None, reason=""):
    """Сохраняет отметку ✔ (1) или ✘ (0). При ✘ обязательна причина."""
    try:
        if type(habit_id) is not int or not 0 < habit_id <= 2**63 - 1:
            raise ValueError
        day = date.fromisoformat(date_str if date_str is not None else models.today_str())
        if day > date.today():
            raise ValueError
        iso = day.isoformat()
        if type(mark) is not int or mark not in (0, 1):
            raise ValueError
        if not isinstance(reason, str) or len(reason) > 500:
            raise ValueError
        clean_reason = reason.strip() if mark == 0 else ""
    except (TypeError, ValueError) as exc:
        raise ValidationError("Проверьте дату, отметку и причину пропуска.") from exc

    if not models.query_one("SELECT 1 FROM habits WHERE id = ?", (habit_id,)):
        raise NotFoundError("Привычка не найдена.")
    if mark == 0 and not clean_reason:
        raise ValidationError("Укажите причину пропуска.")

    done_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    models.execute(
        "INSERT INTO habit_marks (date, habit_id, mark, reason, done_at) "
        "VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(date, habit_id) DO UPDATE SET mark=excluded.mark, "
        "reason=excluded.reason, done_at=CASE WHEN habit_marks.mark=excluded.mark "
        "THEN habit_marks.done_at ELSE excluded.done_at END",
        (iso, habit_id, mark, clean_reason, done_at),
    )
    return {"date": iso, "habit_id": habit_id, "mark": mark, "reason": clean_reason}
