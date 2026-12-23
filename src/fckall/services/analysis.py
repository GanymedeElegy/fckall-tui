# -*- coding: utf-8 -*-
"""Доменный сервис анализа и устойчивости:
- Недельный обзор
- Протокол пропуска и напоминания о возврате
- Маркеры восстановления
- Энерго-аудит
- Защитный контур
- Отчёт без оценки
"""

from datetime import date, datetime, time, timedelta

from fckall.core import excel_import
from fckall.core import models
from fckall.services import sleep
from fckall.services.constants import (
    OBSESSIVENESS_QUESTIONS,
    PERIOD_LABELS,
    SKIP_REASONS,
    resolve_week,
    validated_week,
    week_label,
)
from fckall.services.errors import ValidationError


# ---------------------------------------------------------------------------
# Напоминания по протоколу пропуска
# ---------------------------------------------------------------------------
def get_skip_reminders(recent_only=False):
    """Подсказывает слот в пределах суток с момента фиксации пропуска."""
    now = datetime.now()
    rows = models.query(
        "SELECT s.id, s.created_at, h.name, g.id AS goal_id, g.minimum "
        "FROM skip_protocol s LEFT JOIN habits h ON h.id = s.habit_id "
        "LEFT JOIN goals g ON g.id = h.goal_id WHERE s.minimum_done = 0 "
        "ORDER BY s.created_at DESC, s.id DESC"
    )
    if not rows:
        return {}
    by_goal = {}
    for block in models.query(
        "SELECT * FROM calendar_blocks WHERE goal_id IS NOT NULL ORDER BY time, id"
    ):
        try:
            start = time.fromisoformat(block["time"])
        except (TypeError, ValueError):
            continue
        by_goal.setdefault(block["goal_id"], []).append(
            (block["weekday"], start, block["title"])
        )

    reminders = {}
    for row in rows:
        try:
            recorded = datetime.fromisoformat(row["created_at"])
            deadline = recorded + timedelta(hours=24)
        except (TypeError, ValueError, OverflowError):
            continue
        expired = now > deadline
        if recent_only and expired:
            continue
        slot = None
        for offset in range(2):
            day = recorded.date() + timedelta(days=offset)
            for weekday, start, title in by_goal.get(row["goal_id"], []):
                if weekday != day.weekday():
                    continue
                when = datetime.combine(day, start)
                if recorded <= when <= deadline:
                    slot = (when, title)
                    break
            if slot:
                break
        reminders[row["id"]] = {
            "name": row["name"],
            "minimum": row["minimum"],
            "expired": expired,
            "deadline": deadline.strftime("%d.%m · %H:%M"),
            "slot": slot[0].strftime("%d.%m · %H:%M") if slot else None,
            "slot_title": slot[1] if slot else None,
            "slot_passed": slot is not None and now > slot[0],
        }
    return reminders


# ---------------------------------------------------------------------------
# Недельный обзор
# ---------------------------------------------------------------------------
def recovery_trends(markers):
    """Показывает изменение между первым и последним замером каждого показателя."""
    trends = []
    for key, label, unit in (
        ("sleep_hours", "Сон", "ч"),
        ("resting_pulse", "Пульс покоя", "уд/мин"),
        ("wellbeing", "Самочувствие", "из 5"),
    ):
        values = [m[key] for m in markers if isinstance(m[key], (int, float))]
        change = None
        if len(values) >= 2:
            delta = round(values[-1] - values[0], 1)
            change = (f"{delta:+g}" if delta else "0").replace(".", ",")
        trends.append(
            {"label": label, "unit": unit, "count": len(values), "change": change}
        )
    return trends


def get_weekly_review(week=None):
    ws = resolve_week(week)
    week_pct = models.overall_percent(ws)
    stats = models.habit_stats(ws)
    max_miss = (
        max((s["max_streak_miss"] for s in stats), default=0)
        if week_pct is not None
        else None
    )
    returns, pending, estimated = models.return_times(ws)
    reasons = models.reason_counts(ws)
    markers = models.query(
        "SELECT * FROM recovery_markers WHERE date >= ? AND date < ? ORDER BY date",
        (ws, (date.fromisoformat(ws) + timedelta(days=7)).isoformat()),
    )
    review = models.query_one(
        "SELECT * FROM weekly_reviews WHERE week_start = ?", (ws,)
    )
    history = models.query(
        "SELECT * FROM weekly_reviews ORDER BY week_start DESC LIMIT 12"
    )
    totals_by_goal = {
        g["id"]: {"name": g["goal"], "done": 0, "total": 0}
        for g in models.query("SELECT id, goal FROM goals ORDER BY id")
    }
    for habit in stats:
        goal_total = totals_by_goal.get(habit["goal_id"])
        if goal_total is not None:
            goal_total["done"] += habit["done"]
            goal_total["total"] += habit["total"]
    monday = date.fromisoformat(ws)
    prev_ws = (monday - timedelta(days=7)).isoformat()
    next_ws = (monday + timedelta(days=7)).isoformat()
    prev_pct = models.overall_percent(prev_ws)
    week_delta = (
        round(week_pct - prev_pct, 1)
        if (week_pct is not None and prev_pct is not None)
        else None
    )
    avg_return = round(sum(returns) / len(returns), 1) if returns else None
    sunday = str(monday + timedelta(days=6))
    return {
        'sleep_week': sleep.week(sunday), 'sleep_trend': sleep.compare(sunday, 7),
        "week_start": ws,
        "prev_week": prev_ws,
        "next_week": next_ws,
        "week_range": week_label(monday),
        "week_pct": week_pct,
        "prev_pct": prev_pct,
        "week_delta": week_delta,
        "max_miss": max_miss,
        "max_return": max(returns, default=None),
        "avg_return": avg_return,
        "pending": pending,
        "estimated": estimated,
        "reasons": reasons,
        "markers": markers,
        "review": review,
        "history": history,
        "goal_totals": list(totals_by_goal.values()),
        "trends": recovery_trends(markers),
    }


def save_weekly_review(week_start_str, correction):
    try:
        ws = validated_week(week_start_str or models.today_str())
    except ValueError as exc:
        raise ValidationError("Укажите действительную дату недели.") from exc
    models.execute(
        "INSERT INTO weekly_reviews (week_start, correction) VALUES (?, ?) "
        "ON CONFLICT(week_start) DO UPDATE SET correction=excluded.correction",
        (ws, (correction or "").strip()),
    )
    return ws


# ---------------------------------------------------------------------------
# Протокол пропуска
# ---------------------------------------------------------------------------
def get_skip_protocol():
    skips = models.query(
        "SELECT s.*, h.name AS habit_name FROM skip_protocol s "
        "LEFT JOIN habits h ON h.id = s.habit_id ORDER BY s.date DESC, s.id DESC"
    )
    habits = models.query("SELECT id, name FROM habits ORDER BY id")
    recent = models.query('SELECT sleep_hours FROM recovery_markers WHERE date BETWEEN ? AND ? '
                          'AND sleep_hours IS NOT NULL', (str(date.today()-timedelta(days=2)), models.today_str()))
    return {
        'recent_sleep': round(sum(r[0] for r in recent)/len(recent), 1) if recent else None,
        'sleep_count': len(recent), 'sleep_week': sleep.week(models.today_str()),
        "skips": skips,
        "habits": habits,
        "reminders": get_skip_reminders(),
    }


def add_skip_protocol(reason, date_str=None, habit_id=None):
    resolved_habit = habit_id or None
    try:
        day = excel_import.iso_day(date_str or models.today_str())
        if day > models.today_str() or reason not in SKIP_REASONS:
            raise ValueError
        if resolved_habit and not models.query_one(
            "SELECT 1 FROM habits WHERE id=?", (resolved_habit,)
        ):
            raise ValueError
    except ValueError as exc:
        raise ValidationError("Проверьте привычку, дату и причину пропуска.") from exc

    with models.transaction() as conn:
        cur = conn.execute(
            "INSERT INTO skip_protocol (habit_id, date, reason) VALUES (?, ?, ?)",
            (resolved_habit, day, reason),
        )
        skip_id = cur.lastrowid
        if resolved_habit:
            existing_mark = conn.execute(
                "SELECT id FROM habit_marks WHERE date = ? AND habit_id = ?",
                (day, resolved_habit),
            ).fetchone()
            if not existing_mark:
                conn.execute(
                    "INSERT INTO habit_marks (date, habit_id, mark, reason, done_at) "
                    "VALUES (?, ?, 0, ?, ?)",
                    (
                        day,
                        resolved_habit,
                        reason,
                        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    ),
                )
        return skip_id


def update_skip_protocol(skip_id, grounding_done, minimum_done, correction=""):
    models.execute(
        "UPDATE skip_protocol SET grounding_done=?, minimum_done=?, "
        "correction=? WHERE id=?",
        (1 if grounding_done else 0, 1 if minimum_done else 0, correction or "", skip_id),
    )


def delete_skip_protocol(skip_id):
    models.execute("DELETE FROM skip_protocol WHERE id = ?", (skip_id,))


# ---------------------------------------------------------------------------
# Маркеры восстановления
# ---------------------------------------------------------------------------
def get_markers(limit=30):
    rows = models.query(
        "SELECT * FROM recovery_markers ORDER BY date DESC LIMIT ?", (limit,)
    )
    chart = list(reversed(rows))
    return {
        "markers": rows,
        "chart": chart,
        "signals": models.check_stop_signals(),
    }


def save_marker(date_str=None, sleep_hours=None, resting_pulse=None, wellbeing=None):
    try:
        day = excel_import.iso_day(date_str or models.today_str())
        if day > models.today_str():
            raise ValueError("дата не может быть в будущем")
        values = excel_import.recovery_values(sleep_hours, resting_pulse, wellbeing)
    except ValueError as exc:
        raise ValidationError(f"Маркеры не сохранены: {exc}.") from exc

    models.execute(
        "INSERT INTO recovery_markers (date, sleep_hours, resting_pulse, wellbeing) "
        "VALUES (?, ?, ?, ?) "
        "ON CONFLICT(date) DO UPDATE SET sleep_hours=CASE WHEN EXISTS "
        "(SELECT 1 FROM sleep_diary WHERE wake_date=excluded.date) THEN sleep_hours ELSE excluded.sleep_hours END, "
        "resting_pulse=excluded.resting_pulse, wellbeing=excluded.wellbeing",
        (day, *values),
    )
    return day


def delete_marker(marker_id):
    with models.transaction() as conn:
        conn.execute('DELETE FROM recovery_markers WHERE id=? AND date NOT IN (SELECT wake_date FROM sleep_diary)', (marker_id,))
        conn.execute('UPDATE recovery_markers SET resting_pulse=NULL, wellbeing=NULL WHERE id=?', (marker_id,))


# ---------------------------------------------------------------------------
# Энерго-аудит
# ---------------------------------------------------------------------------
def get_energy_audit(date_str=None):
    today = models.today_str()
    try:
        day = min(excel_import.iso_day(date_str or today), today)
    except ValueError:
        day = today
    entries = {
        row["period"]: row
        for row in models.query("SELECT * FROM energy_audit WHERE date = ?", (day,))
    }
    valid = (
        "date BETWEEN '0001-01-01' AND ? AND date(date, '+0 days') = date "
        "AND period IN ('morning', 'day', 'evening') AND energy BETWEEN 1 AND 5"
    )
    first = models.query_one(
        f"SELECT MIN(date) AS day FROM energy_audit WHERE {valid}", (today,)
    )["day"]
    first_day = date.fromisoformat(first) if first else None
    last_day = first_day + timedelta(days=6) if first_day else None
    analysis = (
        models.query(
            "SELECT period, ROUND(AVG(energy), 2) AS avg_energy, COUNT(*) AS n "
            f"FROM energy_audit WHERE {valid} AND date BETWEEN ? AND ? GROUP BY period "
            "ORDER BY CASE period WHEN 'morning' THEN 0 WHEN 'day' THEN 1 ELSE 2 END",
            (today, first, last_day.isoformat()),
        )
        if last_day
        else []
    )
    best = max((row["avg_energy"] for row in analysis), default=None)
    best_periods = [row["period"] for row in analysis if row["avg_energy"] == best]
    history = models.query(
        "SELECT * FROM energy_audit ORDER BY date DESC, "
        "CASE period WHEN 'evening' THEN 0 WHEN 'day' THEN 1 ELSE 2 END LIMIT 30"
    )
    return {
        "date": day,
        "entries": entries,
        "analysis": analysis,
        "audit_count": sum(row["n"] for row in analysis),
        'sleep_trend': sleep.compare(day),
        "best_periods": best_periods,
        "audit_range": f"{first_day:%d.%m.%Y} — {last_day:%d.%m.%Y}" if first_day else None,
        "history": history,
        "period_labels": dict(PERIOD_LABELS),
    }


def save_energy_audit(date_str=None, morning=None, day=None, evening=None):
    raw_map = {"morning": morning, "day": day, "evening": evening}
    try:
        iso = excel_import.iso_day(date_str or models.today_str())
        entries = [
            (period, excel_import.number(raw_map[period], "Энергия", 1, 5, True))
            for period in ("morning", "day", "evening")
        ]
        if iso > models.today_str() or all(value is None for _, value in entries):
            raise ValueError
    except ValueError as exc:
        raise ValidationError(
            "Укажите дату не позднее сегодняшней и хотя бы одну оценку энергии от 1 до 5."
        ) from exc

    with models.transaction() as conn:
        for period, value in entries:
            if value is not None:
                conn.execute(
                    "INSERT INTO energy_audit (date, period, energy) "
                    "VALUES (?, ?, ?) "
                    "ON CONFLICT(date, period) DO UPDATE SET energy=excluded.energy",
                    (iso, period, value),
                )
    return iso


# ---------------------------------------------------------------------------
# Защитный контур
# ---------------------------------------------------------------------------
PROTECTION_SETTING_KEYS = (
    "weekly_load_ceiling",
    "sleep_min",
    "sleep_max",
    "free_day",
    "deload_week",
    "external_controller",
    "plan_b",
)


def get_protection():
    markers = models.query("SELECT * FROM stop_markers ORDER BY id")
    answers = models.query("SELECT question, answer FROM obsessiveness_answers")
    answer_map = {a["question"]: a["answer"] for a in answers}
    settings = {
        "weekly_load_ceiling": models.get_setting("weekly_load_ceiling", ""),
        "sleep_min": models.get_setting("sleep_min", "7"),
        "sleep_max": models.get_setting("sleep_max", "9"),
        "free_day": models.get_setting("free_day", ""),
        "deload_week": models.get_setting("deload_week", ""),
        "external_controller": models.get_setting("external_controller", ""),
        "plan_b": models.get_setting("plan_b", ""),
    }
    obs = [{"q": q, "a": answer_map.get(q, 0)} for q in OBSESSIVENESS_QUESTIONS]
    obs_count = sum(1 for o in obs if o["a"])
    return {
        "settings": settings,
        "markers": markers,
        "obs": obs,
        "obs_count": obs_count,
        "signals": models.check_stop_signals(),
    }


def save_protection(settings_values, active_marker_ids=None, obs_flags=None):
    with models.transaction() as conn:
        profile = conn.execute('SELECT * FROM sleep_profile WHERE id=1').fetchone()
        if profile and ('sleep_min' in settings_values or 'sleep_max' in settings_values):
            try:
                low = max(420, round(float(settings_values.get('sleep_min') or 7)*60))
                high = min(600, round(float(settings_values.get('sleep_max') or 10)*60))
            except (ValueError, OverflowError) as exc:
                raise ValidationError('Проверьте границы сна.') from exc
            if low > high:
                raise ValidationError('В диапазон должна попадать цель сна от 7 до 10 часов.')
            target = max(low, min(high, profile['target_sleep_minutes']))
            if target != profile['target_sleep_minutes']:
                if profile['window_mode'] != 'stabilize':
                    raise ValidationError('Сначала остановите программу сна или включите текущую цель в диапазон.')
                conn.execute('UPDATE sleep_profile SET target_sleep_minutes=? WHERE id=1', (target,))
        for key in PROTECTION_SETTING_KEYS:
            if key in settings_values:
                conn.execute(
                    "INSERT INTO settings (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (key, str(settings_values.get(key, "")).strip()),
                )
        if active_marker_ids is not None:
            active_set = {int(mid) for mid in active_marker_ids}
            for m in conn.execute("SELECT id FROM stop_markers").fetchall():
                conn.execute(
                    "UPDATE stop_markers SET active = ? WHERE id = ?",
                    (1 if m["id"] in active_set else 0, m["id"]),
                )
        if obs_flags is not None:
            conn.execute("DELETE FROM obsessiveness_answers")
            for i, q in enumerate(OBSESSIVENESS_QUESTIONS):
                val = 1 if (i < len(obs_flags) and obs_flags[i]) else 0
                conn.execute(
                    "INSERT INTO obsessiveness_answers (question, answer) VALUES (?, ?)",
                    (q, val),
                )


def add_stop_marker(text):
    clean = (text or "").strip()
    if not clean:
        raise ValidationError("Введите текст стоп-маркера.")
    return models.execute(
        "INSERT INTO stop_markers (text, active) VALUES (?, 1)", (clean,)
    )


def delete_stop_marker(marker_id):
    models.execute("DELETE FROM stop_markers WHERE id = ?", (marker_id,))


# ---------------------------------------------------------------------------
# Отчёт без оценки
# ---------------------------------------------------------------------------
def get_reports(limit=14):
    rows = models.query("SELECT * FROM reports ORDER BY date DESC LIMIT ?", (limit,))
    recipient = models.get_setting("report_recipient", "")
    return {"reports": rows, "recipient": recipient}


def submit_report(mark, date_str=None, recipient=""):
    try:
        iso = excel_import.iso_day(date_str or models.today_str())
        if iso > models.today_str():
            raise ValueError
    except ValueError as exc:
        raise ValidationError("Укажите корректную дату не позднее сегодняшней.") from exc
    mark_int = 1 if str(mark) == "1" or mark is True else 0
    clean_recipient = (recipient or "").strip()
    with models.transaction() as conn:
        conn.execute(
            "INSERT INTO reports (date, mark, recipient, sent_at) "
            "VALUES (?, ?, ?, ?) "
            "ON CONFLICT(date) DO UPDATE SET mark=excluded.mark, "
            "recipient=excluded.recipient, sent_at=excluded.sent_at",
            (iso, mark_int, clean_recipient, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        conn.execute(
            "INSERT INTO settings (key, value) VALUES ('report_recipient', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (clean_recipient,),
        )
    return {"date": iso, "mark": mark_int, "recipient": clean_recipient}
