# -*- coding: utf-8 -*-
"""Доменный сервис дашборда («Сегодня») и счётчиков навигации."""

from datetime import date, timedelta

from fckall.core import agenda
from fckall.core import models
from fckall.services.analysis import get_skip_reminders
from fckall.services import sleep
from fckall.services.constants import (
    IMPLEMENTATION_PHASES,
    MONTHS,
    WEEKDAYS,
    resolve_week,
    week_label,
)


def get_nav_badges():
    """Счётчики-бейджи для шапки/навигации (общие для веб-версии и TUI)."""
    day_key = models.today_str()
    open_habits_today = models.query_one(
        "SELECT COUNT(*) AS c FROM habits h "
        "LEFT JOIN habit_marks m ON m.habit_id = h.id AND m.date = ? "
        "WHERE h.active = 1 AND m.id IS NULL",
        (day_key,),
    )["c"]
    anki_summary = models.anki_today_summary()
    active_skip_count = len(get_skip_reminders(recent_only=True))
    rhythm = sleep.daily_context()
    return {
        'rhythm': rhythm,
        'sleep': int(bool(rhythm and rhythm['active'] and (rhythm['morning'] or (rhythm['evening'] and not rhythm['checked'])))),
        "open_habits": open_habits_today,
        "anki_ready": anki_summary["ready"],
        "active_skips": active_skip_count,
        "stop_signals": len(models.check_stop_signals()),
    }


def get_dashboard_state(week=None):
    """Собирает все данные экрана «Сегодня» без привязки к Flask URL."""
    day = date.today()
    day_key = day.isoformat()
    ws = resolve_week(week)
    monday = date.fromisoformat(ws)
    prev_ws = (monday - timedelta(days=7)).isoformat()
    next_ws = (monday + timedelta(days=7)).isoformat()

    stats = models.habit_stats(ws)
    week_total = sum(s["total"] for s in stats)
    week_done = sum(s["done"] for s in stats)
    week_pct = round(100 * week_done / week_total, 1) if week_total else None
    prev_pct = models.overall_percent(prev_ws)
    week_delta = (
        round(week_pct - prev_pct, 1)
        if (week_pct is not None and prev_pct is not None)
        else None
    )
    returns, pending, estimated = models.return_times(ws)
    avg_return = round(sum(returns) / len(returns), 1) if returns else None
    criteria = {
        "total": week_total,
        "done": week_done,
        "missed": week_total - week_done,
        "percent": week_pct,
        "prev_percent": prev_pct,
        "delta": week_delta,
        "percent_ok": week_total > 0 and week_done * 100 >= week_total * 80,
        "max_miss": max(s["max_streak_miss"] for s in stats) if week_total else None,
        "max_return": max(returns, default=None),
        "avg_return": avg_return,
        "return_pending": pending,
        "return_estimated": estimated,
        "signals": models.check_stop_signals(),
    }

    habits = models.query(
        "SELECT h.id, h.name, h.goal_id, g.goal AS goal_name, g.rank AS goal_rank, "
        "g.minimum AS goal_minimum, m.mark, m.reason "
        "FROM habits h "
        "LEFT JOIN goals g ON g.id = h.goal_id "
        "LEFT JOIN habit_marks m ON m.habit_id = h.id AND m.date = ? "
        "WHERE h.active = 1 ORDER BY h.id",
        (day_key,),
    )
    habit_done = sum(h["mark"] == 1 for h in habits)
    habit_missed = sum(h["mark"] == 0 for h in habits)
    habit_open = len(habits) - habit_done - habit_missed
    today_pct = round(100 * habit_done / len(habits)) if habits else None

    latest = models.query_one(
        "SELECT * FROM recovery_markers WHERE date <= ? ORDER BY date DESC LIMIT 1",
        (day_key,),
    )
    fresh_marker = models.query_one(
        "SELECT 1 FROM recovery_markers WHERE date BETWEEN ? AND ? "
        "AND (sleep_hours IS NOT NULL OR resting_pulse IS NOT NULL) LIMIT 1",
        ((day - timedelta(days=1)).isoformat(), day_key),
    )
    active_goals = models.query(
        "SELECT id, goal, minimum, norm, rank, weekly_metric FROM goals "
        "WHERE active = 1 ORDER BY CASE rank WHEN 'A' THEN 0 WHEN 'B' THEN 1 ELSE 2 END, id"
    )
    priorities = [g for g in active_goals if g["rank"] == "A"]
    blocks = agenda.local_blocks()

    starter_flags = {
        "goals": bool(active_goals),
        "blocks": bool(blocks),
        "habits": bool(habits),
    }

    phase = models.get_setting("implementation_phase", "0")
    phase_info = next(
        (p for p in IMPLEMENTATION_PHASES if p["phase"] == phase),
        IMPLEMENTATION_PHASES[0],
    )
    today_report = models.query_one(
        "SELECT mark FROM reports WHERE date = ?", (day_key,)
    )
    weekly_rev = models.query_one(
        "SELECT correction FROM weekly_reviews WHERE week_start = ?",
        (models.week_start(),),
    )
    dynamics = {
        "d7": models.period_metrics(7, day_key),
        "d30": models.period_metrics(30, day_key),
        "d90": models.period_metrics(90, day_key),
    }
    activity_14d = models.recent_activity_days(14, day_key)
    planned_load = models.weekly_planned_load()
    load_ceiling = models.get_setting("weekly_load_ceiling", "")
    anki_summary = models.anki_today_summary()
    obs_count = models.query_one(
        "SELECT COUNT(*) AS c FROM obsessiveness_answers WHERE answer = 1"
    )["c"]
    ritual_rows = models.query(
        "SELECT block, step_order, step_type, text FROM ritual_steps ORDER BY block, step_order"
    )
    ritual_map = {}
    for step in ritual_rows:
        ritual_map.setdefault(step["block"], []).append(dict(step))

    rhythm = sleep.daily_context()
    return {
        'rhythm': rhythm,
        'sleep_trend': sleep.compare(day_key) if rhythm and rhythm['active'] else None,
        "criteria": criteria,
        "stats": stats,
        "week_start": ws,
        "prev_week": prev_ws,
        "next_week": next_ws,
        "current_week": ws == models.week_start(),
        "week_range": week_label(monday),
        "day_key": day_key,
        "date_label": f"{WEEKDAYS[day.weekday()]} · {day.day} {MONTHS[day.month - 1]} {day.year}",
        "schedule": agenda.make_agenda(day, 1, blocks),
        "phase": phase_info,
        "starter_flags": starter_flags,
        "habits": habits,
        "habit_done": habit_done,
        "habit_missed": habit_missed,
        "habit_open": habit_open,
        "today_pct": today_pct,
        "latest": latest,
        "fresh_marker": fresh_marker,
        "priorities": priorities,
        "active_goals": active_goals,
        "today_report": today_report,
        "weekly_rev": weekly_rev,
        "reminders": get_skip_reminders(recent_only=True),
        "dynamics": dynamics,
        "activity_14d": activity_14d,
        "planned_load": planned_load,
        "load_ceiling": load_ceiling,
        "anki_summary": anki_summary,
        "obs_count": obs_count,
        "ritual_map": ritual_map,
    }
