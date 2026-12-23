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
import plistlib
import sqlite3
import tempfile
import time as _time
from contextlib import contextmanager
from datetime import date, datetime, timedelta

from fckall.core import anki
from fckall.core import anki_core
from fckall.core import anki_media

# Корень репозитория (три уровня выше src/fckall/core/models.py).
PROJECT_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)

# Путь к файлу базы данных: переменная окружения SUPER_DISCIPLINA_DB или data.db в корне проекта.
_DEFAULT_DB_PATH = os.path.join(PROJECT_ROOT, "data.db")
DB_PATH = os.path.abspath(os.environ.get("SUPER_DISCIPLINA_DB") or _DEFAULT_DB_PATH)

BUSY_TIMEOUT_MS = 5000
_LOCK_RETRY_ATTEMPTS = 3
_LOCK_RETRY_DELAY = 0.05

# Стандартные пути к Info.plist установленной macOS .app
APP_INFO_PLIST_PATHS = (
    "/Applications/F#CK ALL.app/Contents/Info.plist",
    os.path.join(
        PROJECT_ROOT,
        "desktop",
        "build",
        "F#CK ALL.app",
        "Contents",
        "Info.plist",
    ),
)


class DatabasePathError(ValueError):
    """Ошибка определения или проверки пути к файлу SQLite."""


class DatabaseBusyError(sqlite3.OperationalError):
    """База данных временно заблокирована (SQLITE_BUSY / SQLITE_LOCKED)."""


def _is_busy_or_locked(exc):
    code = getattr(exc, "sqlite_errorcode", None)
    if code in (
        getattr(sqlite3, "SQLITE_BUSY", 5),
        getattr(sqlite3, "SQLITE_LOCKED", 6),
    ):
        return True
    msg = str(exc).lower()
    return "locked" in msg or "busy" in msg


def find_app_db_path(plist_paths=None):
    """Определяет путь к data.db установленной macOS .app через SDProjectPath в Info.plist."""
    candidates = plist_paths if plist_paths is not None else APP_INFO_PLIST_PATHS
    for plist_path in candidates:
        if not plist_path or not os.path.isfile(plist_path):
            continue
        try:
            with open(plist_path, "rb") as fh:
                info = plistlib.load(fh)
        except Exception as exc:
            raise DatabasePathError(
                f"Не удалось прочитать конфигурацию macOS .app ({plist_path}): {exc}"
            ) from exc
        project_path = info.get("SDProjectPath")
        if not project_path or not isinstance(project_path, str):
            raise DatabasePathError(
                f"В {plist_path} отсутствует ключ SDProjectPath."
            )
        db_file = os.path.abspath(os.path.join(os.path.expanduser(project_path), "data.db"))
        if not os.path.exists(db_file):
            raise DatabasePathError(
                f"База данных macOS .app не найдена: {db_file} (SDProjectPath={project_path})."
            )
        if os.path.isdir(db_file):
            raise DatabasePathError(f"Путь к базе macOS .app указывает на каталог: {db_file}")
        if not os.access(db_file, os.R_OK | os.W_OK):
            raise DatabasePathError(
                f"Нет прав чтения/записи для базы macOS .app: {db_file}"
            )
        return db_file
    raise DatabasePathError(
        "Установленное приложение macOS .app (F#CK ALL.app) не найдено."
    )


def _validate_explicit_db_path(raw_path, source_label, must_exist=True):
    """Проверяет явно заданный путь БД без скрытого создания пустого файла."""
    if not raw_path or not str(raw_path).strip():
        raise DatabasePathError(f"Пустой путь к базе данных ({source_label}).")
    resolved = os.path.abspath(os.path.expanduser(str(raw_path).strip()))
    if os.path.isdir(resolved):
        raise DatabasePathError(f"Указанный путь ({source_label}) является каталогом: {resolved}")
    parent = os.path.dirname(resolved)
    if not parent or not os.path.isdir(parent):
        raise DatabasePathError(
            f"Родительский каталог базы данных ({source_label}) не существует: {parent}"
        )
    if os.path.exists(resolved):
        if not os.access(resolved, os.R_OK | os.W_OK):
            raise DatabasePathError(
                f"Нет прав чтения/записи для базы данных ({source_label}): {resolved}"
            )
    else:
        if must_exist:
            raise DatabasePathError(
                f"Файл базы данных ({source_label}) не найден: {resolved}"
            )
        if not os.access(parent, os.W_OK):
            raise DatabasePathError(
                f"Нет прав записи в каталог для создания базы ({source_label}): {parent}"
            )
    return resolved


def resolve_db_path(db_path=None, app_db=False, env=None, plist_paths=None,
                    allow_create_explicit=False):
    """Определяет абсолютный путь к SQLite БД по единому приоритету:
    1) --db PATH
    2) --app-db (через SDProjectPath в Info.plist установленной .app)
    3) SUPER_DISCIPLINA_DB
    4) data.db в корне репозитория
    """
    if db_path and app_db:
        raise DatabasePathError(
            "Нельзя одновременно указывать --db и --app-db. Выберите один источник базы."
        )
    if db_path:
        return _validate_explicit_db_path(
            db_path, "--db", must_exist=not allow_create_explicit
        )
    if app_db:
        return find_app_db_path(plist_paths=plist_paths)
    environ = os.environ if env is None else env
    env_db = environ.get("SUPER_DISCIPLINA_DB", "").strip()
    if env_db:
        return _validate_explicit_db_path(
            env_db, "SUPER_DISCIPLINA_DB", must_exist=not allow_create_explicit
        )
    return os.path.abspath(_DEFAULT_DB_PATH)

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

CREATE TABLE IF NOT EXISTS decks (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    name                TEXT NOT NULL UNIQUE,
    source              TEXT DEFAULT '',    -- из какого файла пришла колода
    new_per_day         INTEGER DEFAULT 20,
    reviews_per_day     INTEGER DEFAULT 200,
    learn_steps         TEXT DEFAULT '',    -- минуты через пробел: «1 10»
    relearn_steps       TEXT DEFAULT '',    -- минуты через пробел: «10»
    graduating_interval INTEGER DEFAULT 1,  -- дни
    easy_interval       INTEGER DEFAULT 4,  -- дни
    maximum_interval    INTEGER DEFAULT 36500,
    interval_modifier   REAL DEFAULT 1.0,
    created_at          TEXT DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS cards (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    deck_id       INTEGER,
    question      TEXT NOT NULL,
    answer        TEXT NOT NULL,
    ease_factor   REAL DEFAULT 2.5,
    interval_days REAL DEFAULT 0,
    repetitions   INTEGER DEFAULT 0,
    due_date      TEXT DEFAULT '',
    due_at        TEXT DEFAULT '',          -- момент показа: «ГГГГ-ММ-ДД ЧЧ:ММ:СС»
    state         INTEGER DEFAULT 0,        -- 0 новая, 1 учится, 2 обзор, 3 переучивается
    step          INTEGER DEFAULT 0,        -- номер шага обучения
    lapses        INTEGER DEFAULT 0,
    suspended     INTEGER DEFAULT 0,
    guid          TEXT DEFAULT '',          -- идентификатор заметки Anki
    tags          TEXT DEFAULT '',
    last_reviewed TEXT DEFAULT '',
    fsrs_json       TEXT DEFAULT '',
    anki_card_id  INTEGER DEFAULT 0         -- id карточки в официальной коллекции Anki
);

CREATE TABLE IF NOT EXISTS card_reviews (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id         INTEGER NOT NULL,
    reviewed_at     TEXT NOT NULL,
    rating          INTEGER NOT NULL,       -- 1 Снова · 2 Трудно · 3 Хорошо · 4 Легко
    state_before    INTEGER,
    interval_before INTEGER,
    interval_after  INTEGER
);

CREATE TABLE IF NOT EXISTS recovery_markers (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    date          TEXT NOT NULL UNIQUE,
    sleep_hours   REAL,
    resting_pulse INTEGER,
    wellbeing     INTEGER                      -- 1..5
);

CREATE TABLE IF NOT EXISTS sleep_profile (
    id                   INTEGER PRIMARY KEY CHECK (id = 1),
    target_wake_time     TEXT NOT NULL DEFAULT '07:00',
    target_sleep_minutes INTEGER NOT NULL DEFAULT 480,
    window_mode          TEXT NOT NULL DEFAULT 'stabilize',
    window_tib_min       INTEGER,
    window_started_date  TEXT DEFAULT '',
    updated_at           TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS sleep_diary (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    wake_date         TEXT NOT NULL UNIQUE,
    bed_time          TEXT NOT NULL,
    wake_time         TEXT NOT NULL,
    sleep_latency_min INTEGER NOT NULL,
    night_wake_min    INTEGER NOT NULL,
    sleepiness        INTEGER,
    caffeine_time     TEXT DEFAULT '',
    alcohol           INTEGER NOT NULL DEFAULT 0,
    note              TEXT DEFAULT '',
    created_at        TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS sleep_screening (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    red_flags     TEXT NOT NULL DEFAULT '[]',
    acknowledged  INTEGER NOT NULL DEFAULT 0,
    updated_at    TEXT DEFAULT ''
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
SCHEMA_VERSION = 6


def migration_sleep_plan(conn):
    from fckall.core.sleep import night_from_row
    for key, definition in {
        'baseline_wake_time': "TEXT DEFAULT ''", 'shift_started_at': "TEXT DEFAULT ''",
        'shift_step_min': 'INTEGER DEFAULT 30', 'shift_every_days': 'INTEGER DEFAULT 2',
        'caffeine_cutoff_hours': 'INTEGER DEFAULT 9', 'wind_down_min': 'INTEGER DEFAULT 60',
        'ritual': "TEXT DEFAULT ''", 'minimum_date': "TEXT DEFAULT ''",
    }.items():
        ensure_column(conn, 'sleep_profile', key, definition)
    needs_backfill = 'previous_hours' not in columns(conn, 'sleep_diary')
    for key, definition in {
        'late_reason': "TEXT DEFAULT ''", 'morning_light': 'INTEGER DEFAULT 0',
        'nap_min': 'INTEGER DEFAULT 0', 'planned_wake': 'TEXT', 'planned_bed': 'TEXT',
        'previous_hours': 'REAL', 'target_min': 'INTEGER', 'cutoff_hours': 'INTEGER',
    }.items():
        ensure_column(conn, 'sleep_diary', key, definition)
    conn.execute('CREATE TABLE IF NOT EXISTS sleep_evening_checkins ('
                 'wake_date TEXT PRIMARY KEY, bed_checkin_at TEXT, checklist_json TEXT)')
    if not needs_backfill:
        return
    for row in conn.execute('SELECT * FROM sleep_diary WHERE planned_wake IS NULL').fetchall():
        value = night_from_row(row)
        if value:
            conn.execute('UPDATE sleep_diary SET previous_hours=(SELECT sleep_hours FROM '
                         'recovery_markers WHERE date=wake_date) WHERE id=?', (row['id'],))
            conn.execute('INSERT INTO recovery_markers(date,sleep_hours) VALUES (?,?) '
                         'ON CONFLICT(date) DO UPDATE SET sleep_hours=excluded.sleep_hours',
                         (row['wake_date'], round(value['asleep_min']/60, 1)))


def migration_anki_core(conn):
    """Версия 5: ссылка на карточку официальной sidecar-коллекции Anki."""
    ensure_column(conn, "cards", "anki_card_id", "INTEGER DEFAULT 0")


def migration_fsrs(conn):
    """Версия 4: состояние памяти официального ядра FSRS хранится рядом со старыми полями."""
    ensure_column(conn, "cards", "fsrs_json", "TEXT DEFAULT ''")


def migration_sleep(conn):
    """Версия 3: отдельные таблицы режима сна; существующие данные не меняются."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sleep_profile (
            id                   INTEGER PRIMARY KEY CHECK (id = 1),
            target_wake_time     TEXT NOT NULL DEFAULT '07:00',
            target_sleep_minutes INTEGER NOT NULL DEFAULT 480,
            window_mode          TEXT NOT NULL DEFAULT 'stabilize',
            window_tib_min       INTEGER,
            window_started_date  TEXT DEFAULT '',
            updated_at           TEXT DEFAULT ''
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sleep_diary (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            wake_date         TEXT NOT NULL UNIQUE,
            bed_time          TEXT NOT NULL,
            wake_time         TEXT NOT NULL,
            sleep_latency_min INTEGER NOT NULL,
            night_wake_min    INTEGER NOT NULL,
            sleepiness        INTEGER,
            caffeine_time     TEXT DEFAULT '',
            alcohol           INTEGER NOT NULL DEFAULT 0,
            note              TEXT DEFAULT '',
            created_at        TEXT DEFAULT ''
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sleep_screening (
            id           INTEGER PRIMARY KEY CHECK (id = 1),
            red_flags    TEXT NOT NULL DEFAULT '[]',
            acknowledged INTEGER NOT NULL DEFAULT 0,
            updated_at   TEXT DEFAULT ''
        )
    """)


def migration_decks(conn):
    """Версия 2: колоды, состояние планировщика Anki и журнал ответов."""
    ensure_column(conn, "cards", "deck_id", "INTEGER")
    ensure_column(conn, "cards", "due_at", "TEXT DEFAULT ''")
    ensure_column(conn, "cards", "state", "INTEGER DEFAULT 0")
    ensure_column(conn, "cards", "step", "INTEGER DEFAULT 0")
    ensure_column(conn, "cards", "lapses", "INTEGER DEFAULT 0")
    ensure_column(conn, "cards", "suspended", "INTEGER DEFAULT 0")
    ensure_column(conn, "cards", "guid", "TEXT DEFAULT ''")
    ensure_column(conn, "cards", "tags", "TEXT DEFAULT ''")
    # Прежние карточки уже были в обороте: считаем их карточками обзора,
    # а срок берём из старой колонки due_date, чтобы ничего не потерялось.
    conn.execute(
        "UPDATE cards SET due_at = substr(due_date, 1, 10) || ' 00:00:00' "
        "WHERE (due_at IS NULL OR due_at = '') AND due_date IS NOT NULL AND due_date != ''"
    )
    conn.execute(
        "UPDATE cards SET state = 2 WHERE (state IS NULL OR state = 0) "
        "AND (repetitions > 0 OR interval_days > 0)"
    )
    # Индекс по новым колонкам создаётся здесь, а не в SCHEMA: в SCHEMA он
    # выполнялся бы до миграции, когда колонок state и due_at ещё нет.
    conn.execute("CREATE INDEX IF NOT EXISTS cards_due ON cards(state, due_at)")


# Шаги вида (версия, функция(conn)). Функция обязана быть идемпотентной:
# на новой базе колонки из SCHEMA уже есть. Пример шага для будущей колонки:
#     ensure_column(conn, "habits", "created_at", "TEXT DEFAULT ''")
MIGRATIONS = [
    (2, migration_decks),
    (3, migration_sleep),
    (4, migration_fsrs),
    (5, migration_anki_core),
    (6, migration_sleep_plan),
]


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
def _apply_connection_pragmas(conn):
    """Устанавливает обязательные per-connection PRAGMA для надёжности и целостности."""
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS:d}")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA synchronous = FULL")


def ensure_wal_mode(conn):
    """Персистентно включает режим WAL для базы данных (если ещё не включён)."""
    row = conn.execute("PRAGMA journal_mode").fetchone()
    mode = (row[0] if row else "").lower()
    if mode != "wal":
        row = conn.execute("PRAGMA journal_mode = WAL").fetchone()
        mode = (row[0] if row else "").lower()
    return mode


def get_db():
    """Возвращает новое подключение к базе с Row-фабрикой и строгими PRAGMA.

    Каждое соединение открывается в текущем потоке и не должно передаваться между потоками.
    """
    conn = sqlite3.connect(DB_PATH, timeout=BUSY_TIMEOUT_MS / 1000.0)
    conn.row_factory = sqlite3.Row
    try:
        _apply_connection_pragmas(conn)
        # Проверяем фактический journal_mode; если БД ещё не в WAL (например, старая БД),
        # переводим в WAL.
        mode_row = conn.execute("PRAGMA journal_mode").fetchone()
        if mode_row and str(mode_row[0]).lower() != "wal":
            conn.execute("PRAGMA journal_mode = WAL")
    except Exception:
        conn.close()
        raise
    return conn


@contextmanager
def db_connection():
    """Контекстный менеджер короткого соединения для чтения с гарантированным close()."""
    conn = get_db()
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction():
    """Контекстный менеджер короткой транзакции записи (BEGIN IMMEDIATE / COMMIT / ROLLBACK).

    Гарантирует закрытие соединения и корректную обработку SQLITE_BUSY / SQLITE_LOCKED.
    """
    conn = get_db()
    try:
        for attempt in range(_LOCK_RETRY_ATTEMPTS):
            try:
                conn.execute("BEGIN IMMEDIATE")
                break
            except sqlite3.OperationalError as exc:
                if _is_busy_or_locked(exc):
                    if attempt + 1 < _LOCK_RETRY_ATTEMPTS:
                        _time.sleep(_LOCK_RETRY_DELAY * (attempt + 1))
                        continue
                    raise DatabaseBusyError(
                        "База данных временно занята другим процессом. Повторите попытку."
                    ) from exc
                raise
        try:
            yield conn
            conn.commit()
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
    except sqlite3.OperationalError as exc:
        if isinstance(exc, DatabaseBusyError):
            raise
        if _is_busy_or_locked(exc):
            raise DatabaseBusyError(
                "База данных временно занята другим процессом. Повторите попытку."
            ) from exc
        raise
    finally:
        conn.close()


def check_wal_status():
    """Возвращает текущие параметры надёжности SQLite для диагностики и тестов."""
    with db_connection() as conn:
        journal_mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
        synchronous = int(conn.execute("PRAGMA synchronous").fetchone()[0])
        busy_timeout = int(conn.execute("PRAGMA busy_timeout").fetchone()[0])
        foreign_keys = int(conn.execute("PRAGMA foreign_keys").fetchone()[0])
    return {
        "db_path": os.path.abspath(DB_PATH),
        "journal_mode": journal_mode,
        "synchronous": synchronous,  # 2 == FULL
        "busy_timeout": busy_timeout,
        "foreign_keys": foreign_keys,
    }


def wal_checkpoint(mode="PASSIVE"):
    """Выполняет WAL checkpoint без блокировки активных читателей (по умолчанию PASSIVE)."""
    allowed = ("PASSIVE", "FULL", "RESTART", "TRUNCATE")
    mode_up = str(mode).upper()
    if mode_up not in allowed:
        raise ValueError(f"Недопустимый режим checkpoint: {mode}")
    with db_connection() as conn:
        row = conn.execute(f"PRAGMA wal_checkpoint({mode_up})").fetchone()
        return {
            "busy": int(row[0]),
            "log": int(row[1]),
            "checkpointed": int(row[2]),
        }


def backup_database(dest_path):
    """Создаёт согласованную резервную копию активной БД через SQLite Online Backup API.

    Запись идёт во временный файл в каталоге назначения с последующим атомарным os.replace().
    """
    dest_abs = os.path.abspath(os.path.expanduser(str(dest_path)))
    dest_dir = os.path.dirname(dest_abs) or "."
    if not os.path.isdir(dest_dir):
        raise ValueError(f"Каталог назначения не существует: {dest_dir}")

    fd, tmp_path = tempfile.mkstemp(prefix=".fckall-backup-", suffix=".db", dir=dest_dir)
    os.close(fd)
    if os.name == "posix":
        os.chmod(tmp_path, 0o600)

    src_conn = None
    dst_conn = None
    try:
        src_conn = get_db()
        dst_conn = sqlite3.connect(tmp_path)
        src_conn.backup(dst_conn)
        dst_conn.commit()
    except Exception:
        if dst_conn is not None:
            dst_conn.close()
            dst_conn = None
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise
    finally:
        if dst_conn is not None:
            dst_conn.close()
        if src_conn is not None:
            src_conn.close()

    os.replace(tmp_path, dest_abs)
    return dest_abs


def init_db():
    """Создаёт схему, включает WAL, доводит схему миграциями и наполняет базу (идемпотентно)."""
    if os.name == 'posix':
        # Защищаем и новые, и уже существующие базы до записи секретной ссылки.
        fd = os.open(DB_PATH, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            os.fchmod(fd, 0o600)
        finally:
            os.close(fd)
    conn = sqlite3.connect(DB_PATH, timeout=BUSY_TIMEOUT_MS / 1000.0)
    conn.row_factory = sqlite3.Row
    try:
        _apply_connection_pragmas(conn)
        ensure_wal_mode(conn)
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
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Вспомогательные функции запросов
# ---------------------------------------------------------------------------
def query(sql, params=()):
    """Выполняет SELECT и возвращает список Row (короткое соединение с close)."""
    with db_connection() as conn:
        return conn.execute(sql, params).fetchall()


def query_one(sql, params=()):
    """Выполняет SELECT и возвращает одну Row или None."""
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql, params=()):
    """Выполняет INSERT/UPDATE/DELETE в короткой транзакции, возвращает lastrowid."""
    with transaction() as conn:
        cur = conn.execute(sql, params)
        return cur.lastrowid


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
    end_d = date.fromisoformat(week_start_date) + timedelta(days=7)
    end = end_d.isoformat()
    start_30 = (date.today() - timedelta(days=29)).isoformat()
    today = today_str()
    habits = query(
        "SELECT h.*, g.goal AS goal_name, g.rank AS goal_rank, g.minimum AS goal_minimum "
        "FROM habits h LEFT JOIN goals g ON g.id = h.goal_id ORDER BY h.active DESC, h.id"
    )
    by_habit = {}
    for mark in query(
        "SELECT habit_id, mark FROM habit_marks WHERE date >= ? AND date < ? ORDER BY date",
        (week_start_date, end),
    ):
        by_habit.setdefault(mark["habit_id"], []).append(mark)
    month_by_habit = {}
    for row in query(
        "SELECT habit_id, COUNT(*) AS total, SUM(CASE WHEN mark = 1 THEN 1 ELSE 0 END) AS done "
        "FROM habit_marks WHERE date >= ? AND date <= ? GROUP BY habit_id",
        (start_30, today),
    ):
        month_by_habit[row["habit_id"]] = (row["done"] or 0, row["total"] or 0)
    result = []
    for h in habits:
        marks = by_habit.get(h["id"], [])
        total = len(marks)
        done = sum(m["mark"] == 1 for m in marks)
        missed = total - done
        percent = round(done * 100.0 / total, 1) if total else None
        m_done, m_total = month_by_habit.get(h["id"], (0, 0))
        percent_30d = round(m_done * 100.0 / m_total, 1) if m_total else None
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
            "goal_name": h["goal_name"] or "",
            "goal_rank": h["goal_rank"] or "",
            "goal_minimum": h["goal_minimum"] or "",
            "active": h["active"],
            "total": total,
            "done": done,
            "missed": missed,
            "percent": percent,
            "percent_30d": percent_30d,
            "month_done": m_done,
            "month_total": m_total,
            "max_streak_miss": max_streak,
            "last_mark": last_mark,
        })
    return result


def overall_percent(week_start_date=None):
    """% выполнения по всем отметкам за неделю (или за всё время)."""
    params = ()
    where = ""
    if week_start_date:
        where = " WHERE m.date >= ? AND m.date < ?"
        end = (date.fromisoformat(week_start_date) + timedelta(days=7)).isoformat()
        params = (week_start_date, end)
    row = query_one(
        "SELECT COUNT(*) AS total, "
        "       SUM(CASE WHEN m.mark = 1 THEN 1 ELSE 0 END) AS done "
        "FROM habit_marks m JOIN habits h ON h.id = m.habit_id" + where,
        params,
    )
    total = row["total"] or 0
    done = row["done"] or 0
    return round(done * 100.0 / total, 1) if total else None


def period_metrics(days, end_date=None):
    """Объективная динамика выполнения за N дней (7 / 30 / 90)."""
    end_d = date.fromisoformat(end_date) if end_date else date.today()
    start_d = end_d - timedelta(days=days - 1)
    row = query_one(
        "SELECT COUNT(*) AS total, "
        "       SUM(CASE WHEN m.mark = 1 THEN 1 ELSE 0 END) AS done, "
        "       COUNT(DISTINCT CASE WHEN m.mark = 1 THEN m.date END) AS active_days "
        "FROM habit_marks m JOIN habits h ON h.id = m.habit_id "
        "WHERE m.date >= ? AND m.date <= ?",
        (start_d.isoformat(), end_d.isoformat()),
    )
    total = row["total"] or 0
    done = row["done"] or 0
    missed = total - done
    percent = round(done * 100.0 / total, 1) if total else None
    return {
        "days": days,
        "total": total,
        "done": done,
        "missed": missed,
        "percent": percent,
        "active_days": row["active_days"] or 0,
    }


def recent_activity_days(days=14, end_date=None):
    """Посуточная лента выполнения за последние N дней для спокойного обзора ритма."""
    dates = last_days(days, end=end_date)
    rows = query(
        "SELECT m.date, COUNT(*) AS total, "
        "       SUM(CASE WHEN m.mark = 1 THEN 1 ELSE 0 END) AS done "
        "FROM habit_marks m JOIN habits h ON h.id = m.habit_id "
        "WHERE m.date >= ? AND m.date <= ? GROUP BY m.date",
        (dates[0], dates[-1]),
    )
    by_day = {r["date"]: (r["done"] or 0, r["total"] or 0) for r in rows}
    today = today_str()
    result = []
    for d in dates:
        done, total = by_day.get(d, (0, 0))
        pct = round(done * 100.0 / total) if total else None
        result.append({
            "date": d,
            "short": d[8:10] + "." + d[5:7],
            "done": done,
            "total": total,
            "percent": pct,
            "today": d == today,
        })
    return result


def weekly_planned_load():
    """Суммарная недельная нагрузка по блокам календаря и разрез по приоритетам."""
    rows = query("SELECT duration, priority, weekday FROM calendar_blocks")
    total_min = 0
    by_priority = {"A": 0, "B": 0, "C": 0}
    days_with_blocks = set()
    for r in rows:
        dur = max(0, int(r["duration"] or 0))
        total_min += dur
        prio = r["priority"] if r["priority"] in by_priority else "B"
        by_priority[prio] += dur
        days_with_blocks.add(r["weekday"])
    return {
        "blocks": len(rows),
        "total_minutes": total_min,
        "total_hours": round(total_min / 60.0, 1),
        "by_priority_hours": {k: round(v / 60.0, 1) for k, v in by_priority.items()},
        "active_weekdays": len(days_with_blocks),
        "free_weekdays": 7 - len(days_with_blocks),
    }


def return_times(week_start_date):
    """Считает часы до следующей ✔ для пропусков выбранной недели."""
    end = (date.fromisoformat(week_start_date) + timedelta(days=7)).isoformat()
    returns, pending, estimated = [], 0, False
    next_done = {}
    for mark in query(
        "SELECT m.habit_id, m.date, m.mark, m.done_at FROM habit_marks m "
        "JOIN habits h ON h.id = m.habit_id "
        "WHERE m.date >= ? AND m.date <= ? ORDER BY m.date DESC",
        (week_start_date, today_str()),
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
                if start_time.date() != start_day or end_time.date() != end_day or end_time < start_time:
                    raise ValueError
                hours = (end_time - start_time).total_seconds() / 3600
            except (TypeError, ValueError):
                hours = max(0, (end_day - start_day).days) * 24
                estimated = True
            returns.append(hours)
    return returns, pending, estimated


def reason_counts(week_start_date=None):
    """Агрегирует причины пропусков (✘) по частоте."""
    params = ()
    where = " WHERE m.mark = 0 AND TRIM(m.reason) != ''"
    if week_start_date:
        end = (date.fromisoformat(week_start_date) + timedelta(days=7)).isoformat()
        where += " AND m.date >= ? AND m.date < ?"
        params = (week_start_date, end)
    rows = query(
        "SELECT TRIM(m.reason) AS reason, COUNT(*) AS c FROM habit_marks m "
        "JOIN habits h ON h.id = m.habit_id" + where +
        " GROUP BY TRIM(m.reason) ORDER BY c DESC",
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
    from fckall.core.sleep import delta
    nights = query('SELECT * FROM sleep_diary WHERE wake_date BETWEEN ? AND ? ORDER BY wake_date DESC LIMIT 3',
                   (str(today - timedelta(days=3)), str(today)))
    if len(nights) == 3 and (date.fromisoformat(nights[0]['wake_date']) - date.fromisoformat(nights[2]['wake_date'])).days == 2:
        if all((r['sleepiness'] or 0) >= 4 for r in nights):
            signals.append('Сильная сонливость три дня подряд — приостановите окно сна и обратитесь к врачу')
        if all(r['planned_wake'] and abs(delta(r['wake_time'], r['planned_wake'])) > 90 for r in nights):
            signals.append('Отклонение подъёма больше 90 минут три дня подряд — пересмотрите шаг режима')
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
# Anki: колоды, настройки и журнал ответов
# ---------------------------------------------------------------------------
DEFAULT_DECK = "Мои карточки"

# Поля колоды decks → ключи настроек планировщика.
DECK_FIELDS = (
    ("learn_steps", "learn_steps"),
    ("relearn_steps", "relearn_steps"),
    ("graduating_interval", "graduating_interval"),
    ("easy_interval", "easy_interval"),
    ("maximum_interval", "maximum_interval"),
    ("interval_modifier", "interval_modifier"),
)


def _steps(text, fallback):
    """«1 10» → [1, 10]. Пустое поле — значения Anki по умолчанию."""
    numbers = [int(part) for part in str(text or "").replace(",", " ").split()
               if part.strip().isdigit() and int(part) > 0]
    return numbers or list(fallback)


def deck_settings(deck=None):
    """Настройки планировщика: значения Anki плюс параметры этой колоды."""
    overrides = {}
    if deck:
        for field, key in DECK_FIELDS:
            value = deck[field] if field in deck.keys() else None
            if field in ("learn_steps", "relearn_steps"):
                overrides[key] = _steps(value, anki.DEFAULT_SETTINGS[key])
            elif isinstance(value, (int, float)) and value > 0:
                overrides[key] = value
    return anki.settings(**overrides)


def ensure_deck(name=DEFAULT_DECK, source=""):
    """id колоды, которая создаётся при первом обращении к ней."""
    name = (name or DEFAULT_DECK).strip() or DEFAULT_DECK
    row = query_one("SELECT id FROM decks WHERE name = ?", (name,))
    if row:
        return row["id"]
    return execute("INSERT INTO decks(name, source) VALUES (?, ?)", (name, source))


def deck_rows():
    """Колоды в порядке создания."""
    return query("SELECT * FROM decks ORDER BY id")


def _card_dicts(deck_id=None):
    """Все неотложенные карточки колоды (или всех колод) как словари."""
    sql = "SELECT * FROM cards"
    params = ()
    if deck_id:
        sql += " WHERE deck_id = ?"
        params = (deck_id,)
    return [dict(row) for row in query(sql, params)]


def card_state_totals(deck_id=None, moment=None):
    """Счётчики для списка колод: новые, в обучении, к повторению, на паузе."""
    moment = moment or anki.now()
    totals = {
        "new": 0, "learning": 0, "learning_due": 0,
        "review": 0, "review_due": 0, "due": 0, "suspended": 0,
    }
    for card in _card_dicts(deck_id):
        if card.get("suspended"):
            totals["suspended"] += 1
            continue
        state = anki.state_of(card)
        if state == anki.NEW:
            totals["new"] += 1
        elif state == anki.REVIEW:
            totals["review"] += 1
            if anki.is_due(card, moment):
                totals["review_due"] += 1
                totals["due"] += 1
        else:
            totals["learning"] += 1
            if anki.is_due(card, moment):
                totals["learning_due"] += 1
                totals["due"] += 1
    return totals


def reviews_today(deck_id=None):
    """Сколько карточек обзора уже отвечено сегодня (ограничение на день)."""
    sql = ("SELECT COUNT(*) AS c FROM card_reviews r JOIN cards c ON c.id = r.card_id "
           "WHERE substr(r.reviewed_at, 1, 10) = ? AND r.state_before = ?")
    params = [today_str(), anki.REVIEW]
    if deck_id:
        sql += " AND c.deck_id = ?"
        params.append(deck_id)
    return query_one(sql, params)["c"]


def answers_today(deck_id=None):
    """Общее число ответов по карточкам за сегодня (все состояния)."""
    sql = ("SELECT COUNT(*) AS c FROM card_reviews r JOIN cards c ON c.id = r.card_id "
           "WHERE substr(r.reviewed_at, 1, 10) = ?")
    params = [today_str()]
    if deck_id:
        sql += " AND c.deck_id = ?"
        params.append(deck_id)
    return query_one(sql, params)["c"]


def due_cards(deck_id=None, moment=None):
    """Очередь показа: сначала обучение, потом обзор, в конце новые.

    Новые карточки и карточки обзора ограничены дневными нормами колоды, как в Anki:
    остальные придут завтра, а не вывалятся все сразу. Обучение не ограничивается.
    """
    moment = moment or anki.now()
    decks = deck_rows()
    new_limits = {row["id"]: row["new_per_day"] or 0 for row in decks}
    review_limits = {row["id"]: row["reviews_per_day"] if row["reviews_per_day"] is not None else 200
                     for row in decks}
    cards = [card for card in _card_dicts(deck_id) if anki.is_due(card, moment)]
    cards.sort(key=lambda card: anki.queue_key(card, moment))
    remaining_new = {key: max(0, limit - new_done_today(key)) for key, limit in new_limits.items()}
    remaining_review = {key: max(0, limit - reviews_today(key)) for key, limit in review_limits.items()}
    queue = []
    for card in cards:
        state = anki.state_of(card)
        key = card.get("deck_id")
        if state == anki.NEW:
            if key in remaining_new:
                if remaining_new[key] <= 0:
                    continue
                remaining_new[key] -= 1
        elif state == anki.REVIEW:
            if key in remaining_review:
                if remaining_review[key] <= 0:
                    continue
                remaining_review[key] -= 1
        queue.append(card)
    return queue


def new_done_today(deck_id=None):
    """Сколько новых карточек этой колоды уже показано сегодня."""
    sql = ("SELECT COUNT(*) AS c FROM card_reviews r JOIN cards c ON c.id = r.card_id "
           "WHERE substr(r.reviewed_at, 1, 10) = ? AND r.state_before = ?")
    params = [today_str(), anki.NEW]
    if deck_id:
        sql += " AND c.deck_id = ?"
        params.append(deck_id)
    return query_one(sql, params)["c"]


def deck_overview(moment=None):
    """Список колод со счётчиками для стартового экрана карточек.

    «Новые» и «к повторению» считаются с учётом дневных норм колоды: показываем,
    сколько карточек реально доступно сегодня, а не сколько их всего в колоде.
    """
    moment = moment or anki.now()
    items = []
    for row in deck_rows():
        totals = card_state_totals(row["id"], moment)
        allowed_new = max(0, (row["new_per_day"] or 0) - new_done_today(row["id"]))
        rev_limit = row["reviews_per_day"] if row["reviews_per_day"] is not None else 200
        allowed_review = max(0, rev_limit - reviews_today(row["id"]))
        totals["new"] = min(totals["new"], allowed_new)
        totals["review_due"] = min(totals["review_due"], allowed_review)
        totals["due"] = totals["learning_due"] + totals["review_due"]
        totals["ready_today"] = totals["due"] + totals["new"]
        total = query_one("SELECT COUNT(*) AS c FROM cards WHERE deck_id = ?",
                          (row["id"],))["c"]
        items.append({**dict(row), "totals": totals, "count": total})
    return items


def anki_today_summary(moment=None):
    """Быстрая SQL-сводка по карточкам Anki для дашборда и бокового бейджа."""
    moment = moment or anki.now()
    now_stamp = anki.stamp(moment)
    today = today_str()
    decks = deck_rows()
    if not decks:
        return {
            "decks": 0, "total_cards": 0, "ready": 0,
            "due": 0, "new": 0, "answered_today": answers_today(),
        }
    due_expr = (
        "CASE WHEN due_at IS NOT NULL AND TRIM(due_at) != '' THEN due_at "
        "WHEN due_date IS NOT NULL AND TRIM(due_date) != '' THEN substr(TRIM(due_date), 1, 10) || ' 00:00:00' "
        "ELSE '' END"
    )
    card_rows = query(
        f"SELECT deck_id, COUNT(*) AS total, "
        f"SUM(CASE WHEN COALESCE(suspended, 0) = 0 AND COALESCE(state, 0) = 0 THEN 1 ELSE 0 END) AS new_cnt, "
        f"SUM(CASE WHEN COALESCE(suspended, 0) = 0 AND COALESCE(state, 0) IN (1, 3) AND ({due_expr} = '' OR {due_expr} <= ?) THEN 1 ELSE 0 END) AS learn_due, "
        f"SUM(CASE WHEN COALESCE(suspended, 0) = 0 AND COALESCE(state, 0) = 2 AND ({due_expr} = '' OR {due_expr} <= ?) THEN 1 ELSE 0 END) AS rev_due "
        f"FROM cards GROUP BY deck_id",
        (now_stamp, now_stamp),
    )
    by_deck = {r["deck_id"]: r for r in card_rows}
    done_rows = query(
        "SELECT c.deck_id, "
        "SUM(CASE WHEN r.state_before = 0 THEN 1 ELSE 0 END) AS new_done, "
        "SUM(CASE WHEN r.state_before = 2 THEN 1 ELSE 0 END) AS rev_done, "
        "COUNT(*) AS all_done "
        "FROM card_reviews r JOIN cards c ON c.id = r.card_id "
        "WHERE substr(r.reviewed_at, 1, 10) = ? GROUP BY c.deck_id",
        (today,),
    )
    done_by_deck = {r["deck_id"]: r for r in done_rows}
    ready = due = new_cnt = total_cards = answered_today = 0
    for row in decks:
        did = row["id"]
        c = by_deck.get(did)
        d = done_by_deck.get(did)
        new_done = (d["new_done"] or 0) if d else 0
        rev_done = (d["rev_done"] or 0) if d else 0
        answered_today += (d["all_done"] or 0) if d else 0
        total_cards += (c["total"] or 0) if c else 0
        raw_new = (c["new_cnt"] or 0) if c else 0
        raw_learn = (c["learn_due"] or 0) if c else 0
        raw_rev = (c["rev_due"] or 0) if c else 0
        allowed_new = max(0, (row["new_per_day"] or 0) - new_done)
        rev_limit = row["reviews_per_day"] if row["reviews_per_day"] is not None else 200
        allowed_rev = max(0, rev_limit - rev_done)
        eff_new = min(raw_new, allowed_new)
        eff_due = raw_learn + min(raw_rev, allowed_rev)
        new_cnt += eff_new
        due += eff_due
        ready += eff_due + eff_new
    return {
        "decks": len(decks),
        "total_cards": total_cards,
        "ready": ready,
        "due": due,
        "new": new_cnt,
        "answered_today": answered_today,
    }


def import_deck(name, cards, source=""):
    """Записывает колоду и её карточки. Возвращает (id, добавлено, пропущено).

    Карточки с тем же guid в этой колоде уже есть: повторная загрузка того же
    файла не удваивает колоду. Карточки без guid добавляются всегда.
    """
    deck_id = ensure_deck(name, source)
    known = {row['guid']: row['id'] for row in query(
        "SELECT id, guid FROM cards WHERE deck_id = ? AND guid != ''", (deck_id,))}
    added = skipped = 0
    updates = {'question': [], 'answer': []}
    for card in cards:
        guid = card.get("guid") or ""
        if guid and guid in known:
            # Restore legacy placeholders only if the original side still matches.
            if known[guid]:
                for side in updates:
                    value = card[side]
                    legacy = anki_media.plain_text(value)
                    if legacy != value:
                        updates[side].append((value, known[guid], legacy))
            known[guid] = None
            skipped += 1
            continue
        if guid:
            known[guid] = None
        execute(
            "INSERT INTO cards(deck_id, question, answer, guid, tags, state, step, due_at, "
            "due_date, interval_days, ease_factor, repetitions, lapses, suspended) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (deck_id, card["question"], card["answer"], guid, card.get("tags", ""),
             card["state"], card.get("step", 0), card["due_at"], card["due_date"],
             card["interval_days"], card["ease_factor"], card["repetitions"],
             card["lapses"], card.get("suspended", 0)),
        )
        added += 1
    if any(updates.values()):
        with transaction() as conn:
            for side, rows in updates.items():
                conn.executemany(f'UPDATE cards SET {side}=? WHERE id=? AND {side}=?', rows)
    return deck_id, added, skipped


def delete_deck(deck_id):
    """Удаляет колоду вместе с её карточками."""
    execute("DELETE FROM card_reviews WHERE card_id IN "
            "(SELECT id FROM cards WHERE deck_id = ?)", (deck_id,))
    execute("DELETE FROM cards WHERE deck_id = ?", (deck_id,))
    execute("DELETE FROM decks WHERE id = ?", (deck_id,))


def grade_card(card_id, rating, moment=None):
    """Ответ по карточке: пересчёт по планировщику Anki и запись в журнал."""
    moment = moment or anki.now()
    row = query_one("SELECT * FROM cards WHERE id = ?", (card_id,))
    if row is None:
        return None
    card = dict(row)
    deck = query_one("SELECT * FROM decks WHERE id = ?", (card.get("deck_id"),)) if card.get("deck_id") else None
    result = anki_core.answer(card, rating, dict(deck) if deck else None, moment, db_path=DB_PATH)
    execute(
        "UPDATE cards SET state=?, step=?, due_at=?, due_date=?, interval_days=?, "
        "ease_factor=?, repetitions=?, lapses=?, last_reviewed=?, fsrs_json=?, "
        "anki_card_id=? WHERE id=?",
        (result["state"], result["step"], result["due_at"], result["due_date"],
         result["interval_days"], result["ease_factor"], result["repetitions"],
         result["lapses"], result["last_reviewed"], result["fsrs_json"],
         result.get("anki_card_id") or card.get("anki_card_id") or 0, card_id),
    )
    execute(
        "INSERT INTO card_reviews(card_id, reviewed_at, rating, state_before, "
        "interval_before, interval_after) VALUES (?, ?, ?, ?, ?, ?)",
        (card_id, result["last_reviewed"], int(rating), anki.state_of(card),
         int(card.get("interval_days") or 0), int(result["interval_days"])),
    )
    return result


def add_card(question, answer, deck_id=None, moment=None):
    """Новая карточка в колоде: сразу готова к показу."""
    state = anki.fresh_card(moment)
    return execute(
        "INSERT INTO cards(deck_id, question, answer, state, step, due_at, due_date, "
        "interval_days, ease_factor, repetitions, lapses, suspended) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)",
        (deck_id or ensure_deck(), question, answer, state["state"], state["step"],
         state["due_at"], state["due_date"], state["interval_days"],
         state["ease_factor"], state["repetitions"], state["lapses"]),
    )


def card_previews(card, moment=None):
    """Подписи к четырём кнопкам ответа, посчитанные официальным ядром Anki."""
    deck = dict(query_one("SELECT * FROM decks WHERE id = ?", (card.get("deck_id"),)) or {})
    return anki_core.preview(card, deck or None, moment, db_path=DB_PATH)


def card_previews_for(cards, moment=None):
    """Подписи кнопок для списка карточек: колоды читаются один раз."""
    moment = moment or anki.now()
    by_deck = {row["id"]: dict(row) for row in deck_rows()}
    return {card["id"]: anki_core.preview(card, by_deck.get(card.get("deck_id")),
                                         moment, db_path=DB_PATH)
            for card in cards}


def card_stats(days=30):
    """Сводка ответов за период: сколько и с какой оценкой."""
    start = (date.today() - timedelta(days=days)).isoformat()
    rows = query(
        "SELECT date(reviewed_at) AS day, COUNT(*) AS total, "
        "SUM(CASE WHEN rating = 1 THEN 1 ELSE 0 END) AS again, "
        "SUM(CASE WHEN rating = 4 THEN 1 ELSE 0 END) AS easy "
        "FROM card_reviews WHERE date(reviewed_at) >= ? GROUP BY day ORDER BY day",
        (start,),
    )
    return [dict(row) for row in rows]
