# -*- coding: utf-8 -*-
"""Доменный сервис календаря, недельных блоков и Google Calendar."""

from datetime import date, time, timedelta

from fckall.core import agenda
from fckall.core import google_calendar
from fckall.core import models
from fckall.services.constants import RANKS, resolve_week, week_label
from fckall.services.errors import ValidationError


def get_calendar_state(week=None, days=7):
    ws = resolve_week(week)
    monday = date.fromisoformat(ws)
    blocks = agenda.local_blocks()
    goals = models.query("SELECT id, goal, rank FROM goals ORDER BY id")
    return {
        "blocks": blocks,
        "goals": goals,
        "schedule": agenda.make_agenda(monday, days, blocks),
        "week_start": ws,
        "week_range": week_label(monday),
        "current_week": ws == models.week_start(),
        "previous_week": (monday - timedelta(weeks=1)).isoformat(),
        "next_week": (monday + timedelta(weeks=1)).isoformat(),
        "refresh_minutes": google_calendar.REFRESH_MINUTES,
        "planned_load": models.weekly_planned_load(),
        "load_ceiling": models.get_setting("weekly_load_ceiling", ""),
    }


def get_today_schedule():
    day = date.today()
    return {
        "day_key": day.isoformat(),
        "schedule": agenda.make_agenda(day, 1),
    }


def _validate_block(weekday, start_time, duration, place, title, priority, goal_id):
    try:
        wd = int(weekday) if weekday is not None and weekday != "" else None
        dur = int(duration) if duration is not None and duration != "" else None
    except (TypeError, ValueError) as exc:
        raise ValidationError(
            "Проверьте название, день, время и длительность блока (5–1440 мин)."
        ) from exc

    clean_title = (title or "").strip()
    start = (start_time or "").strip()
    if (
        wd not in range(7)
        or dur not in range(5, 1441)
        or not clean_title
        or priority not in RANKS
        or len(start) != 5
    ):
        raise ValidationError(
            "Проверьте название, день, время и длительность блока (5–1440 мин)."
        )
    try:
        start = time.fromisoformat(start).strftime("%H:%M")
    except ValueError as exc:
        raise ValidationError(
            "Проверьте название, день, время и длительность блока (5–1440 мин)."
        ) from exc

    resolved_goal = None
    if goal_id not in (None, ""):
        if not models.query_one("SELECT 1 FROM goals WHERE id=?", (goal_id,)):
            raise ValidationError(
                "Проверьте название, день, время и длительность блока (5–1440 мин)."
            )
        resolved_goal = int(goal_id)

    return (
        wd,
        start,
        dur,
        (place or "").strip(),
        clean_title,
        priority,
        resolved_goal,
    )


def create_block(weekday, start_time, duration, title, priority="B", place="", goal_id=None):
    values = _validate_block(weekday, start_time, duration, place, title, priority, goal_id)
    return models.execute(
        "INSERT INTO calendar_blocks (weekday, time, duration, place, title, "
        "priority, goal_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
        values,
    )


def update_block(block_id, weekday, start_time, duration, title, priority="B", place="", goal_id=None):
    values = _validate_block(weekday, start_time, duration, place, title, priority, goal_id)
    models.execute(
        "UPDATE calendar_blocks SET weekday=?, time=?, duration=?, place=?, "
        "title=?, priority=?, goal_id=? WHERE id=?",
        (*values, block_id),
    )


def delete_block(block_id):
    models.execute("DELETE FROM calendar_blocks WHERE id = ?", (block_id,))


def connect_google_feed(feed_url):
    try:
        google_calendar.connect(feed_url or "")
    except google_calendar.CalendarError as exc:
        raise ValidationError(str(exc)) from exc


def sync_google_feed(force=True):
    try:
        google_calendar.refresh(force=force)
    except google_calendar.CalendarError as exc:
        raise ValidationError(str(exc)) from exc


def disconnect_google_feed():
    try:
        google_calendar.disconnect()
    except google_calendar.CalendarError as exc:
        raise ValidationError(str(exc)) from exc
