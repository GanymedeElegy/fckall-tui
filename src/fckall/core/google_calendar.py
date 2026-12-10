"""Подписка на Google Calendar только для чтения и её локальный снимок."""

import logging
import re
import sqlite3
import ssl
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from http.client import HTTPException
from threading import Lock
from urllib.error import HTTPError
from urllib.request import HTTPSHandler, HTTPRedirectHandler, Request, build_opener

import certifi
from icalendar import Calendar
import recurring_ical_events

from fckall.core import models

PAST_DAYS = 28
FUTURE_DAYS = 35
REFRESH_MINUTES = 30
MAX_BYTES = 8 * 1024 * 1024
MAX_EVENTS = 5000
UTC = timezone.utc

# Принимаем ровно адреса iCal, которые выдаёт Google, а не произвольный URL.
FEED_URL = re.compile(
    r"https://calendar\.google\.com/calendar/ical/"
    r"(?:[A-Za-z0-9._@+~!-]|%[A-Fa-f0-9]{2})+/"
    r"(?:private-[A-Za-z0-9_-]+|public)/basic\.ics"
)
_sync_lock = Lock()


class CalendarError(ValueError):
    """Сообщение для интерфейса. Не содержит адреса или содержимого календаря."""


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def validated_url(value):
    url = value.strip()
    if len(url) > 2048 or not FEED_URL.fullmatch(url):
        raise CalendarError("Вставьте адрес iCal из настроек Google Calendar (с окончанием /basic.ics).")
    return url


def download_feed(url):
    url = validated_url(url)
    context = ssl.create_default_context(cafile=certifi.where())
    opener = build_opener(NoRedirects(), HTTPSHandler(context=context))
    try:
        with opener.open(Request(url, headers={"Accept": "text/calendar"}), timeout=8) as response:
            content = response.read(MAX_BYTES + 1)
    except HTTPError as error:
        error.close()
        if error.code in (401, 403, 404, 410) or 300 <= error.code < 400:
            raise CalendarError("Google не отдал календарь. Проверьте адрес и настройки доступа.") from None
        raise CalendarError("Google Calendar временно не отвечает. Попробуйте позже.") from None
    except (OSError, HTTPException) as error:
        reason = getattr(error, "reason", error)
        if isinstance(reason, ssl.SSLCertVerificationError):
            raise CalendarError("Не удалось проверить сертификат Google. Проверьте дату и время на Mac.") from None
        raise CalendarError("Не удалось связаться с Google. Проверьте интернет и попробуйте снова.") from None
    if len(content) > MAX_BYTES:
        raise CalendarError("Лента Google больше 8 МБ. Подключите календарь с меньшей историей.")
    return content


def parse_events(content, first, end):
    """Разворачивает повторы в диапазоне [first, end), в часовом поясе Mac."""
    start_at = datetime.combine(first, time.min).astimezone(UTC)
    end_at = datetime.combine(end, time.min).astimezone(UTC)
    try:
        calendar = Calendar.from_ical(content)
        if calendar.name != "VCALENDAR" or str(calendar.get("VERSION")) != "2.0":
            raise ValueError
        # Google Calendar планирует повторения по дням, неделям, месяцам или годам.
        # Не разворачиваем высокочастотные правила из сторонних импортов.
        for event in calendar.walk("VEVENT"):
            rules = event.get("RRULE", [])
            for rule in rules if isinstance(rules, list) else [rules]:
                if (str(rule["FREQ"][0]).upper() not in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY")
                        or any(key in rule for key in ("BYHOUR", "BYMINUTE", "BYSECOND"))):
                    raise CalendarError("В ленте есть повторы чаще одного раза в день. Подключите другой календарь.")
        # Запас по границам нужен для календарных дат без времени и плавающих часов.
        expanded = recurring_ical_events.of(calendar).between(
            start_at - timedelta(days=1), end_at + timedelta(days=1),
        )
        if len(expanded) > MAX_EVENTS:
            raise CalendarError("В ленте слишком много событий за период. Подключите другой календарь.")
        events = []
        for item in expanded:
            if str(item.get("STATUS", "")).upper() == "CANCELLED":
                continue
            start, stop = item.start, item.end
            all_day = not isinstance(start, datetime)
            if all_day:
                if not (start < end and stop > first):
                    continue
            else:
                start, stop = start.astimezone(UTC), stop.astimezone(UTC)
                if start >= end_at or stop < start_at or (start < start_at and stop == start_at):
                    continue
            events.append((
                start.isoformat(), stop.isoformat(), int(all_day),
                int(str(item.get("TRANSP", "OPAQUE")).upper() != "TRANSPARENT"),
                str(item.get("SUMMARY", "")).strip()[:500] or "Без названия",
                str(item.get("LOCATION", "")).strip()[:500],
            ))
    except CalendarError:
        raise
    except Exception:
        # Сторонний парсер может включить исходную строку ленты в текст ошибки.
        raise CalendarError("Google вернул ленту, которую не удалось прочитать как iCal.") from None
    return events


def _save_feed(url):
    content = download_feed(url)
    today = date.today()
    first, end = today - timedelta(days=PAST_DAYS), today + timedelta(days=FUTURE_DAYS + 1)
    events = parse_events(content, first, end)
    timestamp = datetime.now(UTC).isoformat(timespec="seconds")
    # Не держим транзакцию во время сети. Новый снимок заменяет старый целиком.
    with closing(models.get_db()) as conn, conn:
        conn.execute(
            "INSERT OR REPLACE INTO google_calendar "
            "(id, feed_url, refreshed_at, attempted_at, range_start, range_end) VALUES (1, ?, ?, ?, ?, ?)",
            (url, timestamp, timestamp, first.isoformat(), end.isoformat()),
        )
        conn.execute("DELETE FROM google_events")
        conn.executemany("INSERT INTO google_events VALUES (?, ?, ?, ?, ?, ?)", events)


def connect(value):
    url = validated_url(value)
    with _sync_lock:
        _save_feed(url)


def refresh(force=False):
    """Пробует обновить снимок, сохраняя последние рабочие данные при ошибке."""
    with _sync_lock:
        row = models.query_one("SELECT feed_url, attempted_at FROM google_calendar WHERE id=1")
        if not row:
            if force:
                raise CalendarError("Сначала подключите Google Calendar.")
            return
        now = datetime.now(UTC)
        if not force and now - datetime.fromisoformat(row["attempted_at"]) < timedelta(minutes=REFRESH_MINUTES):
            return
        try:
            _save_feed(row["feed_url"])
        except CalendarError as error:
            models.execute("UPDATE google_calendar SET attempted_at=?, last_error=? WHERE id=1",
                           (now.isoformat(timespec="seconds"), str(error)))
            if force:
                raise


def disconnect():
    with _sync_lock, closing(models.get_db()) as conn, conn:
        conn.execute("DELETE FROM google_calendar")
        conn.execute("DELETE FROM google_events")


def monitor(stop):
    """Работает вместе с локальным сервером, не затрагивая чтение страниц."""
    while not stop.is_set():
        try:
            refresh()
        except sqlite3.OperationalError:
            # Например, импорт Excel временно удерживает блокировку SQLite.
            logging.getLogger(__name__).warning("Не удалось обновить снимок Google в SQLite. Повторю позже.")
        stop.wait(60)


def snapshot(first, end):
    """Состояние подписки (без секрета) и сохранённые события для [first, end)."""
    def midnight(day):
        return datetime.combine(day, time.min).astimezone(UTC).isoformat()

    with closing(models.get_db()) as conn, conn:
        conn.execute("BEGIN")
        row = conn.execute(
            "SELECT refreshed_at, attempted_at, range_start, range_end, last_error "
            "FROM google_calendar WHERE id=1",
        ).fetchone()
        if not row:
            return None, []
        events = conn.execute(
            "SELECT * FROM google_events WHERE "
            "(all_day = 1 AND starts_at < ? AND ends_at > ?) OR "
            "(all_day = 0 AND starts_at < ? AND ends_at >= ?) ORDER BY starts_at",
            (end.isoformat(), first.isoformat(), midnight(end), midnight(first)),
        ).fetchall()
    state = dict(row)
    state["updated_label"] = datetime.fromisoformat(row["refreshed_at"]).astimezone().strftime("%d.%m · %H:%M")
    state["covered"] = row["range_start"] <= first.isoformat() and end.isoformat() <= row["range_end"]
    state["range_label"] = (date.fromisoformat(row["range_start"]).strftime("%d.%m.%Y") + " — "
                            + (date.fromisoformat(row["range_end"]) - timedelta(days=1)).strftime("%d.%m.%Y"))
    return state, events
