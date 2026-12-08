# -*- coding: utf-8 -*-
"""Модель данных приложения «Супер-дисциплина».

Хранение — SQLite (файл data.db, создаётся автоматически). Здесь описана
схема базы, функции подключения, вспомогательные запросы и сидирование
начальных значений (стартовые ритуалы, настройки).

Все функции используют стандартный модуль sqlite3 — без внешних ORM,
чтобы приложение оставалось лёгким и работало офлайн.
"""

import json
import os
import sqlite3
from datetime import date, datetime, timedelta

# Путь к файлу базы данных — рядом с этим модулем.
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.db")

# ---------------------------------------------------------------------------
# Схема базы данных
# ---------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS goals (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    goal          TEXT NOT NULL,
    result        TEXT DEFAULT '',
    deadline      TEXT DEFAULT '',
    serves        TEXT DEFAULT '',
    process       TEXT DEFAULT '',
    norm          TEXT DEFAULT '',
    minimum       TEXT DEFAULT '',
    trigger       TEXT DEFAULT '',
    weekly_metric TEXT DEFAULT '',
    rank          TEXT DEFAULT 'C',          -- A / B / C
    active        INTEGER DEFAULT 1,
    created_at    TEXT DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS habits (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    name    TEXT NOT NULL,
    goal_id INTEGER,
    active  INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS habit_marks (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    date     TEXT NOT NULL,                  -- YYYY-MM-DD
    habit_id INTEGER NOT NULL,
    mark     INTEGER NOT NULL,               -- 1 = ✔, 0 = ✘
    reason   TEXT DEFAULT '',
    done_at  TEXT DEFAULT '',
    UNIQUE(date, habit_id)
);

CREATE TABLE IF NOT EXISTS calendar_blocks (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    weekday  INTEGER NOT NULL,               -- 0 = Пн ... 6 = Вс
    time     TEXT NOT NULL,                  -- HH:MM
    duration INTEGER DEFAULT 60,             -- минуты
    place    TEXT DEFAULT '',
    title    TEXT NOT NULL,
    priority TEXT DEFAULT 'B',               -- A / B / C
    goal_id  INTEGER
);

-- Отдельно от настроек: секретный адрес и кеш не должны попадать в Excel.
CREATE TABLE IF NOT EXISTS google_calendar (
    id           INTEGER PRIMARY KEY CHECK (id = 1),
    feed_url     TEXT NOT NULL,
    refreshed_at TEXT NOT NULL,
    attempted_at TEXT NOT NULL,
    range_start  TEXT NOT NULL,
    range_end    TEXT NOT NULL,
    last_error   TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS google_events (
    starts_at TEXT NOT NULL,
    ends_at   TEXT NOT NULL,
    all_day   INTEGER NOT NULL,
    busy      INTEGER NOT NULL,
    title     TEXT NOT NULL,
    place     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS google_events_start ON google_events(starts_at);

CREATE TABLE IF NOT EXISTS if_then_plans (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    condition TEXT NOT NULL,
    action    TEXT NOT NULL,
    habit_id  INTEGER
);

CREATE TABLE IF NOT EXISTS ritual_steps (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    block      TEXT NOT NULL,                -- IT / Спорт / Язык
    step_order INTEGER DEFAULT 0,
    step_type  TEXT DEFAULT 'physical',      -- physical / mechanics
    text       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reports (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    date      TEXT NOT NULL UNIQUE,
    mark      INTEGER NOT NULL,              -- 1 = ✔, 0 = ✘
    recipient TEXT DEFAULT '',
    sent_at   TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS cards (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    question      TEXT NOT NULL,
    answer        TEXT NOT NULL,
    ease_factor   REAL DEFAULT 2.5,
    interval_days REAL DEFAULT 0,
    repetitions   INTEGER DEFAULT 0,
    due_date      TEXT DEFAULT '',
    last_reviewed TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS recovery_markers (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    date          TEXT NOT NULL UNIQUE,
    sleep_hours   REAL,
    resting_pulse INTEGER,
    wellbeing     INTEGER                      -- 1..5
);

CREATE TABLE IF NOT EXISTS energy_audit (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    date   TEXT NOT NULL,
    period TEXT NOT NULL,                     -- morning / day / evening
    energy INTEGER,                           -- 1..5
    UNIQUE(date, period)
);

CREATE TABLE IF NOT EXISTS weekly_reviews (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    week_start TEXT NOT NULL UNIQUE,
    correction TEXT DEFAULT '',
    created_at TEXT DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS skip_protocol (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    habit_id       INTEGER,
    date           TEXT NOT NULL,
    reason         TEXT DEFAULT '',
    grounding_done INTEGER DEFAULT 0,
    minimum_done   INTEGER DEFAULT 0,
    correction     TEXT DEFAULT '',
    created_at     TEXT DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS stop_markers (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    text   TEXT NOT NULL,
    active INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS obsessiveness_answers (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    question TEXT NOT NULL,
    answer   INTEGER DEFAULT 0               -- 1 = признак есть
);

CREATE TABLE IF NOT EXISTS implementation_progress (
    task_key TEXT PRIMARY KEY,
    done     INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


# ---------------------------------------------------------------------------
# Версия схемы и миграции
# ---------------------------------------------------------------------------
# Схема выше создаёт базу с нуля. На уже существующей базе CREATE TABLE
# IF NOT EXISTS ничего не меняет, поэтому новая колонка появится только
# через шаг в MIGRATIONS. Номер текущей версии хранится в самом файле базы
# (PRAGMA user_version), а не в настройках: он нужен ещё до их появления.
SCHEMA_VERSION = 1

# Шаги вида (версия, функция(conn)). Функция обязана быть идемпотентной:
# на новой базе колонки из SCHEMA уже есть. Пример шага для будущей колонки:
#     ensure_column(conn, "habits", "created_at", "TEXT DEFAULT ''")
MIGRATIONS = []


def columns(conn, table):
    """Имена колонок таблицы (пустое множество, если таблицы ещё нет)."""
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


def ensure_column(conn, table, name, definition):
    """Добавляет колонку, если её нет. Возвращает True, если колонка добавлена."""
    if name in columns(conn, table):
        return False
    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
    return True


def schema_version(conn):
    """Версия схемы, записанная в файле базы."""
    return conn.execute("PRAGMA user_version").fetchone()[0]


def migrate(conn):
    """Доводит базу до SCHEMA_VERSION по шагам. Возвращает итоговую версию."""
    version = schema_version(conn)
    if version >= SCHEMA_VERSION:
        return version
    if not conn.in_transaction:
        # DDL в SQLite тоже транзакционен, но только внутри явной транзакции.
        conn.execute("BEGIN IMMEDIATE")
    try:
        for step_version, step in MIGRATIONS:
            if step_version > version:
                step(conn)
                version = step_version
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION:d}")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return version


# Начальные шаги стартового ритуала для блоков A (раздел 5 методички).
DEFAULT_RITUAL = [
    # IT
    ("IT", 1, "physical", "Сесть за стол"),
    ("IT", 2, "physical", "Открыть IntelliJ и нужный проект"),
    ("IT", 3, "physical", "Запустить приложение или тесты"),
    ("IT", 4, "mechanics", "2 минуты механики (без решений)"),
    # Спорт
    ("Спорт", 1, "physical", "Надеть форму"),
    ("Спорт", 2, "physical", "Подойти к тренажёру"),
    ("Спорт", 3, "physical", "Включить таймер и пульсометр"),
    ("Спорт", 4, "mechanics", "2 минуты механики (без решений)"),
    # Язык
    ("Язык", 1, "physical", "Сесть за учебное место"),
    ("Язык", 2, "physical", "Открыть приложение"),
    ("Язык", 3, "physical", "Пройти первые 5 карточек"),
    ("Язык", 4, "mechanics", "2 минуты механики (без решений)"),
]

# Значения настроек по умолчанию.
DEFAULT_SETTINGS = {
    "theme": "dark",
    "morning_reminder": "07:00",
    "evening_reminder": "21:00",
    "report_recipient": "",
    "implementation_phase": "0",
    "weekly_load_ceiling": "",
    "sleep_min": "7",
    "sleep_max": "9",
    "free_day": "Воскресенье",
    "deload_week": "Раз в 4–6 недель",
    "external_controller": "",
    "plan_b": "",
}

# Стоп-маркеры по умолчанию (раздел 7 методички).
DEFAULT_STOP_MARKERS = [
    "Боль или травма",
    "Сон меньше 6 часов три дня подряд",
    "Пульс покоя выше обычного на 5+ ударов несколько дней",
    "Падение результатов две недели подряд",
    "Пропал интерес к самому процессу",
]


# ---------------------------------------------------------------------------
# Подключение и инициализация
# ---------------------------------------------------------------------------
def get_db():
    """Возвращает новое подключение к базе с Row-фабрикой."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    """Создаёт схему, доводит её миграциями и наполняет базу (идемпотентно)."""
    if os.name == 'posix':
        # Защищаем и новые, и уже существующие базы до записи секретной ссылки.
        fd = os.open(DB_PATH, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            os.fchmod(fd, 0o600)
        finally:
            os.close(fd)
    conn = get_db()
    conn.executescript(SCHEMA)
    migrate(conn)

    # Начальные шаги ритуала — только если таблица пуста.
    count = conn.execute("SELECT COUNT(*) AS c FROM ritual_steps").fetchone()["c"]
    if count == 0:
        conn.executemany(
            "INSERT INTO ritual_steps (block, step_order, step_type, text) "
            "VALUES (?, ?, ?, ?)",
            DEFAULT_RITUAL,
        )

    # Начальные настройки — только для отсутствующих ключей.
    for key, value in DEFAULT_SETTINGS.items():
        exists = conn.execute(
            "SELECT 1 FROM settings WHERE key = ?", (key,)
        ).fetchone()
        if exists is None:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?)", (key, value)
            )

    # Стоп-маркеры по умолчанию.
    count = conn.execute("SELECT COUNT(*) AS c FROM stop_markers").fetchone()["c"]
    if count == 0:
        conn.executemany(
            "INSERT INTO stop_markers (text, active) VALUES (?, 1)",
            [(m,) for m in DEFAULT_STOP_MARKERS],
        )

    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Вспомогательные функции запросов
# ---------------------------------------------------------------------------
def query(sql, params=()):
    """Выполняет SELECT и возвращает список Row."""
    conn = get_db()
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return rows


def query_one(sql, params=()):
    """Выполняет SELECT и возвращает одну Row или None."""
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql, params=()):
    """Выполняет INSERT/UPDATE/DELETE, возвращает lastrowid."""
    conn = get_db()
    cur = conn.execute(sql, params)
    conn.commit()
    last_id = cur.lastrowid
    conn.close()
    return last_id


# ---------------------------------------------------------------------------
# Настройки (key -> value)
# ---------------------------------------------------------------------------
def get_setting(key, default=""):
    row = query_one("SELECT value FROM settings WHERE key = ?", (key,))
    return row["value"] if row else default


def set_setting(key, value):
    execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )


def get_json_setting(key, default):
    """Читает настройку как JSON-объект (с fallback)."""
    raw = get_setting(key, "")
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return default


def set_json_setting(key, value):
    set_setting(key, json.dumps(value, ensure_ascii=False))


# ---------------------------------------------------------------------------
# Утилиты дат
# ---------------------------------------------------------------------------
def today_str():
    return date.today().isoformat()


def week_start(date_str=None):
    """Возвращает понедельник недели для указанной даты (по умолчанию сегодня)."""
    d = date.fromisoformat(date_str) if date_str else date.today()
    return (d - timedelta(days=d.weekday())).isoformat()


def last_days(n, end=None):
    """Список дат (YYYY-MM-DD) за последние n дней включительно до end."""
    end_d = date.fromisoformat(end) if end else date.today()
    return [(end_d - timedelta(days=i)).isoformat() for i in range(n - 1, -1, -1)]


# ---------------------------------------------------------------------------
# Статистика для трекера и недельного обзора
# ---------------------------------------------------------------------------
def habit_stats(week_start_date):
    """Считает выполнение и серии отметок по привычкам за выбранную неделю."""
    end = (date.fromisoformat(week_start_date) + timedelta(days=7)).isoformat()
    habits = query("SELECT * FROM habits ORDER BY id")
    by_habit = {}
    for mark in query(
        "SELECT habit_id, mark FROM habit_marks WHERE date >= ? AND date < ? ORDER BY date",
        (week_start_date, end),
    ):
        by_habit.setdefault(mark["habit_id"], []).append(mark)
    result = []
    for h in habits:
        marks = by_habit.get(h["id"], [])
        total = len(marks)
        done = sum(m["mark"] == 1 for m in marks)
        percent = round(done * 100.0 / total, 1) if total else None
        max_streak = 0
        current = 0
        last_mark = None
        for m in marks:
            last_mark = m["mark"]
            if m["mark"] == 0:
                current += 1
                max_streak = max(max_streak, current)
            else:
                current = 0
        result.append({
            "id": h["id"],
            "name": h["name"],
            "goal_id": h["goal_id"],
            "active": h["active"],
            "total": total,
            "done": done,
            "percent": percent,
            "max_streak_miss": max_streak,
            "last_mark": last_mark,
        })
    return result


def overall_percent(week_start_date=None):
    """% выполнения по всем отметкам за неделю (или за всё время)."""
    params = ()
    where = ""
    if week_start_date:
        where = " WHERE date >= ? AND date < ?"
        end = (date.fromisoformat(week_start_date) + timedelta(days=7)).isoformat()
        params = (week_start_date, end)
    row = query_one(
        "SELECT COUNT(*) AS total, "
        "       SUM(CASE WHEN mark = 1 THEN 1 ELSE 0 END) AS done "
        "FROM habit_marks" + where,
        params,
    )
    total = row["total"] or 0
    done = row["done"] or 0
    return round(done * 100.0 / total, 1) if total else None


def return_times(week_start_date):
    """Считает часы до следующей ✔ для пропусков выбранной недели."""
    end = (date.fromisoformat(week_start_date) + timedelta(days=7)).isoformat()
    returns, pending, estimated = [], 0, False
    next_done = {}
    for mark in query(
        "SELECT habit_id, date, mark, done_at FROM habit_marks WHERE date >= ? "
        "AND date <= ? ORDER BY date DESC", (week_start_date, today_str()),
    ):
        habit_id = mark["habit_id"]
        if mark["mark"] == 1:
            next_done[habit_id] = mark
        elif mark["date"] < end:
            done = next_done.get(habit_id)
            if not done:
                pending += 1
                continue
            try:
                start_day = date.fromisoformat(mark["date"][:10])
                end_day = date.fromisoformat(done["date"][:10])
            except ValueError:
                continue
            try:
                start_time = datetime.fromisoformat(mark["done_at"])
                end_time = datetime.fromisoformat(done["done_at"])
                if start_time.date() != start_day or end_time.date() != end_day:
                    raise ValueError
                hours = (end_time - start_time).total_seconds() / 3600
            except (TypeError, ValueError):
                hours = (end_day - start_day).days * 24
                estimated = True
            returns.append(hours)
    return returns, pending, estimated


def reason_counts(week_start_date=None):
    """Агрегирует причины пропусков (✘) по частоте."""
    params = ()
    where = " WHERE mark = 0 AND reason != ''"
    if week_start_date:
        end = (date.fromisoformat(week_start_date) + timedelta(days=7)).isoformat()
        where += " AND date >= ? AND date < ?"
        params = (week_start_date, end)
    rows = query(
        "SELECT reason, COUNT(*) AS c FROM habit_marks" + where +
        " GROUP BY reason ORDER BY c DESC",
        params,
    )
    return [{"reason": r["reason"], "count": r["c"]} for r in rows]


def check_stop_signals():
    """Проверяет стоп-сигналы по маркерам восстановления (раздел 7).

    Возвращает список строк-предупреждений.
    """
    today = date.today()
    markers = query(
        "SELECT date, sleep_hours, resting_pulse FROM recovery_markers "
        "WHERE date BETWEEN ? AND ?",
        ((today - timedelta(days=9)).isoformat(), today.isoformat()),
    )
    by_day = {m["date"]: m for m in markers}

    def recent_values(key, length):
        # Если сегодняшнее поле ещё пусто, проверяем серию до вчерашнего дня.
        # Ведём отдельные серии: запись сна не должна скрывать сигнал по пульсу.
        current = by_day.get(today.isoformat())
        first = 0 if current is not None and isinstance(current[key], (int, float)) else 1
        values = []
        for offset in range(first, first + length):
            marker = by_day.get((today - timedelta(days=offset)).isoformat())
            value = marker[key] if marker is not None else None
            values.append(value if isinstance(value, (int, float)) else None)
        return values

    signals = []
    sleep = recent_values("sleep_hours", 3)
    if all(value is not None and value < 6 for value in sleep):
        signals.append("Сон меньше 6 часов три дня подряд")

    # Последние два замера сравниваем с предыдущими днями, а не с ними же.
    pulse = recent_values("resting_pulse", 9)
    baseline = [value for value in pulse[2:] if value is not None]
    if len(baseline) >= 3:
        threshold = sum(baseline) / len(baseline) + 5
        if all(value is not None and value >= threshold for value in pulse[:2]):
            signals.append("Пульс покоя выше обычного на 5+ ударов несколько дней")
    return signals


# ---------------------------------------------------------------------------
# SM-2 (алгоритм интервального повторения)
# ---------------------------------------------------------------------------
def sm2_schedule(card, quality):
    """Обновляет карточку по алгоритму SM-2 и возвращает новые значения.

    quality — оценка 0..5 (>=3 значит «вспомнил»).
    """
    ease = card["ease_factor"]
    repetitions = card["repetitions"]
    interval = card["interval_days"]

    if quality < 3:
        repetitions = 0
        interval = 0
    else:
        repetitions += 1
        if repetitions == 1:
            interval = 1
        elif repetitions == 2:
            interval = 6
        else:
            interval = round(interval * ease)
        ease = ease + (0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02))
        ease = max(1.3, ease)

    due = (date.today() + timedelta(days=int(interval))).isoformat()
    return {
        "ease_factor": round(ease, 2),
        "interval_days": int(interval),
        "repetitions": repetitions,
        "due_date": due,
        "last_reviewed": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def due_cards():
    """Карточки, которые пора повторить (due_date <= сегодня)."""
    today = today_str()
    return query(
        "SELECT * FROM cards WHERE due_date = '' OR due_date IS NULL "
        "OR due_date <= ? ORDER BY due_date",
        (today,),
    )
