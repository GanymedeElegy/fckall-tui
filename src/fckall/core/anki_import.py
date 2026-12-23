# -*- coding: utf-8 -*-
"""Чтение настоящих колод Anki: .apkg, .colpkg и одиночный .anki2.

Формат .apkg — это обычный ZIP с базой SQLite внутри:

* ``collection.anki2`` — база схемы 11 (её понимают все версии Anki);
* ``collection.anki21`` — база схемы 11 из Anki 2.1 (тот же SQLite);
* ``collection.anki21b`` — база схемы 18, сжатая zstd (Anki 2.1.50+);
* ``media`` — список картинок и звуков (JSON или protobuf).

База коллекции содержит таблицы ``col`` (в ней JSON колод и типов заметок),
``notes`` (тексты через разделитель ``\\x1f``) и ``cards`` (состояние
планировщика: тип, очередь, срок, интервал, ease, число повторов).

Модуль ничего не пишет в базу приложения: он возвращает разобранные
колоды и карточки, а сохранением занимается вызывающий код.
При наличии media_dir сохраняет вложения локально.
"""

import html
import io
import json
import os
import re
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timedelta

from fckall.core import anki, anki_media

ZIP_MAGIC = b"PK\x03\x04"
SQLITE_MAGIC = b"SQLite format 3\x00"
ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"

# Порядок, в котором пробуем базы внутри архива: сначала та, что читается
# без внешних библиотек, затем сжатая (нужен модуль zstandard).
COLLECTION_FILES = ("collection.anki21", "collection.anki2", "collection.anki21b")
ALLOWED_EXTENSIONS = (".apkg", ".colpkg", ".anki2", ".anki21")

FIELD_SEPARATOR = "\x1f"
CLOZE = re.compile(r"\{\{c\d+::(.*?)(?:::(.*?))?\}\}", re.S)
SOUND = re.compile(r"\[sound:([^\]]*)\]", re.I)
IMAGE = re.compile(r"<img\b[^>]*>", re.I)
SRC = re.compile(r'''\ssrc\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))''', re.I)
BLOCK_TAG = re.compile(r"</?(?:div|p|br|li|tr|h[1-6])\b[^>]*>", re.I)
TAG = re.compile(r"<[^>]+>")


class AnkiImportError(Exception):
    """Файл не похож на колоду Anki или использует неподдерживаемый формат."""


# ---------------------------------------------------------------------------
# Текст заметки
# ---------------------------------------------------------------------------
def to_text(value, media=None):
    """HTML из поля заметки → читаемый текст (без разметки и медиа-вставок)."""
    text = value or ""
    def image(match):
        src = SRC.search(match.group())
        if media and src:
            name = next((s for s in src.groups() if s), '')
            return media.resolve(html.unescape(name), 'image') or '[изображение]'
        return '[изображение]'

    def sound(match):
        name = html.unescape(match.group(1))
        return (media and media.resolve(name, 'audio')) or '[звук]'

    text = IMAGE.sub(image, text)
    text = SOUND.sub(sound, text)
    text = BLOCK_TAG.sub("\n", text)
    text = TAG.sub("", text)
    text = html.unescape(text)
    text = text.replace("\xa0", " ")
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def is_cloze(fields):
    """Заметка на основе пропусков (cloze): в первом поле есть {{c1::…}}."""
    return bool(CLOZE.search(fields[0] if fields else ""))


def cloze_sides(value, media=None):
    """Две стороны заметки-пропуска: вопрос с [...] и ответ с ответами."""
    question = CLOZE.sub(lambda m: "[…]" if not m.group(2) else f"[{m.group(2)}]", value)
    answer = CLOZE.sub(lambda m: m.group(1), value)
    return to_text(question, media), to_text(answer, media)


# ---------------------------------------------------------------------------
# Разбор файла
# ---------------------------------------------------------------------------
def read(data, filename="", moment=None, media_dir=None):
    """Разбирает файл колоды.

    Возвращает список колод: ``[{'name', 'cards', 'notes'}, …]``, где
    ``cards`` — готовые строки для таблицы ``cards`` приложения.
    """
    moment = moment or anki.now()
    extension = os.path.splitext(filename or "")[1].lower()
    if extension and extension not in ALLOWED_EXTENSIONS:
        raise AnkiImportError(
            "Поддерживаются файлы Anki: " + ", ".join(ALLOWED_EXTENSIONS) + "."
        )
    if not data:
        raise AnkiImportError("Файл пустой.")

    if data[:4] == ZIP_MAGIC:
        return _read_archive(data, moment, media_dir)
    if data[:16] == SQLITE_MAGIC:
        return _read_collection(data, moment)
    if data[:4] == ZSTD_MAGIC:
        raise AnkiImportError(
            "Файл сжат целиком (zstd). Экспортируйте колоду в Anki как .apkg "
            "с включённым пунктом совместимости со старыми версиями."
        )
    raise AnkiImportError("Это не файл Anki: ожидается .apkg, .colpkg или .anki2.")


def _read_archive(data, moment, media_dir):
    """ZIP-архив: разбираем все найденные базы и берём самую полную."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise AnkiImportError("Архив повреждён: не удалось прочитать .apkg.")
    with archive:
        names = set(archive.namelist())
        media = anki_media.PackageMedia(archive, media_dir) if media_dir and 'media' in names else None
        if not any(name in names for name in COLLECTION_FILES):
            raise AnkiImportError(
                "В архиве нет базы коллекции Anki (collection.anki2)."
            )
        best = None
        unsupported = False
        for name in COLLECTION_FILES:
            if name not in names:
                continue
            blob = archive.read(name)
            if name.endswith("b") and blob[:4] == ZSTD_MAGIC:
                blob = _decompress(blob)
                if blob is None:
                    unsupported = True
                    continue
            try:
                decks = _read_collection(blob, moment, media)
            except AnkiImportError:
                continue
            size = sum(len(deck["cards"]) for deck in decks)
            if best is None or size > best[0] or (size == best[0] and name.endswith('b')):
                best = (size, decks)
        if best is None or best[0] == 0:
            if unsupported:
                raise AnkiImportError(
                    "Колода сохранена в сжатом формате Anki 2.1.50+ (zstd). "
                    "При экспорте включите совместимость со старыми версиями "
                    "или установите модуль zstandard."
                )
            raise AnkiImportError("В архиве не нашлось карточек: колода пустая.")
        decks = best[1]
        for deck in decks:
            deck["warning"] = ''
        return decks


def _decompress(blob):
    """Распаковка zstd, если модуль доступен. Иначе None."""
    try:
        import zstandard
    except ImportError:
        return None
    try:
        return zstandard.ZstdDecompressor().decompress(blob, max_output_size=1 << 30)
    except Exception:
        return None


def _read_collection(blob, moment, media=None):
    """Читает базу коллекции из памяти через временный файл."""
    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "collection.db")
        with open(path, "wb") as handle:
            handle.write(blob)
        connection = sqlite3.connect(path)
        connection.row_factory = sqlite3.Row
        try:
            return _parse(connection, moment, media)
        except sqlite3.DatabaseError:
            raise AnkiImportError("База внутри файла повреждена или это не Anki.")
        finally:
            connection.close()


def _tables(connection):
    rows = connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
    return {row["name"] for row in rows}


def _columns(connection, table):
    try:
        return {row["name"] for row in connection.execute(f'PRAGMA table_info("{table}")')}
    except sqlite3.DatabaseError:
        return set()


def _parse(connection, moment, media=None):
    tables = _tables(connection)
    if not {"notes", "cards"} <= tables:
        raise AnkiImportError("В базе нет таблиц notes и cards: это не коллекция Anki.")

    deck_names, note_types, created = _meta(connection, tables)
    notes = _notes(connection, tables)
    cards = _cards(connection, tables)
    if not cards:
        raise AnkiImportError("Колода не содержит карточек.")

    grouped = {}
    for card in cards:
        note = notes.get(card["nid"])
        if note is None:
            continue
        front, back = _sides(note, card["ord"], note_types.get(note["mid"]), media)
        if not front:
            continue
        record = _card_record(card, note, front, back, created, moment)
        grouped.setdefault(card["did"], []).append(record)

    decks = []
    for deck_id, records in grouped.items():
        decks.append({
            "name": deck_names.get(deck_id) or f"Импорт {deck_id}",
            "cards": records,
            "notes": len(records),
        })
    if not decks:
        raise AnkiImportError("Колода не содержит карточек.")
    decks.sort(key=lambda deck: deck["name"])
    return decks


def _meta(connection, tables):
    """Названия колод, типы заметок и момент создания коллекции."""
    deck_names, note_types, created = {}, {}, None
    row = None
    if "col" in tables:
        columns = _columns(connection, "col")
        selected = [name for name in ("decks", "models", "crt") if name in columns]
        if selected:
            try:
                row = connection.execute(
                    "SELECT " + ", ".join(selected) + " FROM col LIMIT 1"
                ).fetchone()
            except sqlite3.DatabaseError:
                row = None
    if row is not None:
        deck_names = _json_decks(row["decks"] if "decks" in row.keys() else "")
        note_types = _json_models(row["models"] if "models" in row.keys() else "")
        created = _epoch(row["crt"] if "crt" in row.keys() else None)

    if not deck_names and "decks" in tables:
        try:
            for item in connection.execute("SELECT id, name FROM decks"):
                deck_names[item["id"]] = item["name"]
        except sqlite3.DatabaseError:
            pass

    if not note_types and {"notetypes", "fields"} <= tables:
        try:
            for item in connection.execute(
                "SELECT nt.id AS ntid, f.name AS name FROM fields f "
                "JOIN notetypes nt ON nt.id = f.ntid ORDER BY f.ord"
            ):
                note_types.setdefault(item["ntid"], []).append(item["name"])
        except sqlite3.DatabaseError:
            pass

    if created is None:
        created = moment
    return deck_names, note_types, created


def _json_decks(raw):
    """{"1": {"name": "Язык", …}} → {1: 'Язык'}."""
    try:
        data = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    names = {}
    for key, value in data.items():
        if isinstance(value, dict) and value.get("name"):
            try:
                names[int(key)] = str(value["name"])
            except (TypeError, ValueError):
                continue
    return names


def _json_models(raw):
    """{"1500…": {"flds": [{"name": "Лицо"}, …]}} → {1500…: ['Лицо', …]}."""
    try:
        data = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    types = {}
    for key, value in data.items():
        if not isinstance(value, dict):
            continue
        names = [str(field.get("name", "")) for field in value.get("flds") or []]
        if names:
            try:
                types[int(key)] = names
            except (TypeError, ValueError):
                continue
    return types


def _epoch(value):
    """Момент создания коллекции: секунды с 1970 года (Anki пишет день)."""
    try:
        seconds = int(value)
    except (TypeError, ValueError):
        return None
    if seconds <= 0:
        return None
    try:
        return datetime.fromtimestamp(seconds)
    except (OverflowError, OSError, ValueError):
        return None


def _notes(connection, tables):
    """Заметки: guid, тип, поля, теги."""
    columns = _columns(connection, "notes")
    selected = ["id", "mid", "flds"]
    for optional in ("guid", "tags"):
        if optional in columns:
            selected.append(optional)
    notes = {}
    for row in connection.execute("SELECT " + ", ".join(selected) + " FROM notes"):
        keys = row.keys()
        notes[row["id"]] = {
            "mid": row["mid"],
            "flds": (row["flds"] or "").split(FIELD_SEPARATOR),
            "guid": row["guid"] if "guid" in keys else "",
            "tags": row["tags"] if "tags" in keys else "",
        }
    return notes


def _cards(connection, tables):
    """Карточки: связи с заметкой и колодой плюс состояние планировщика."""
    columns = _columns(connection, "cards")
    wanted = ("id", "nid", "did", "ord", "type", "queue", "due", "ivl",
              "factor", "reps", "lapses")
    selected = [name for name in wanted if name in columns]
    cards = []
    for row in connection.execute("SELECT " + ", ".join(selected) + " FROM cards"):
        record = {name: row[name] for name in selected}
        record.setdefault("ord", 0)
        record.setdefault("type", 0)
        record.setdefault("queue", 0)
        record.setdefault("due", 0)
        record.setdefault("ivl", 0)
        record.setdefault("factor", 0)
        record.setdefault("reps", 0)
        record.setdefault("lapses", 0)
        record["did"] = record.get("did") or 1
        cards.append(record)
    return cards


def _sides(note, order, field_names, media=None):
    """Вопрос и ответ карточки по полям заметки."""
    fields = note["flds"]
    if is_cloze(fields):
        front, back = cloze_sides(fields[0], media)
        extras = [to_text(value, media) for value in fields[1:]]
        return front, '\n'.join(filter(None, [back, *extras]))
    names = list(field_names or [])
    names += [""] * (len(fields) - len(names))
    pairs = list(zip(names, fields))
    if len(pairs) > 1 and (order or 0) % 2 == 1:
        # Обратная карточка типа «Basic (and reversed)»: стороны меняются,
        # но подпись остаётся у своего поля.
        pairs = [pairs[1]] + [pairs[0]] + pairs[2:]
    front = to_text(pairs[0][1], media)
    parts = []
    for title, value in pairs[1:]:
        text = to_text(value, media)
        if not text:
            continue
        parts.append(f"{title}: {text}" if title else text)
    return front, "\n".join(parts)


def _card_record(card, note, front, back, created, moment):
    """Строка таблицы ``cards`` с сохранённым состоянием планировщика."""
    state = _state(card)
    interval = _interval(card, state)
    ease = _ease(card)
    due = _due(card, state, created, moment)
    return {
        "question": front,
        "answer": back,
        "guid": str(note.get("guid") or ""),
        "tags": str(note.get("tags") or ""),
        "state": state,
        "due_at": anki.stamp(due),
        "due_date": due.date().isoformat(),
        "interval_days": interval,
        "ease_factor": ease,
        "repetitions": max(0, _int(card.get("reps"))),
        "lapses": max(0, _int(card.get("lapses"))),
        "step": 0,
        "suspended": 1 if _int(card.get("queue")) < 0 else 0,
        "last_reviewed": "",
    }


def _state(card):
    """Тип карточки Anki → состояние приложения."""
    card_type = _int(card.get("type"))
    return {0: anki.NEW, 1: anki.LEARNING, 2: anki.REVIEW, 3: anki.RELEARNING}.get(
        card_type, anki.NEW
    )


def _interval(card, state):
    """Интервал в днях: у обучающихся карточек Anki хранит секунды."""
    interval = _int(card.get("ivl"))
    if state in (anki.LEARNING, anki.RELEARNING):
        return 0
    return max(0, interval)


def _ease(card):
    """ease-фактор: Anki хранит промилле (2500 → 2,5)."""
    factor = _int(card.get("factor"))
    if factor <= 0:
        return anki.DEFAULT_SETTINGS["starting_ease"]
    return max(anki.DEFAULT_SETTINGS["minimum_ease"], round(factor / 1000.0, 2))


def _due(card, state, created, moment):
    """Срок показа: дни от создания коллекции или секунды для обучения."""
    due = _int(card.get("due"))
    try:
        if state == anki.REVIEW:
            day = created.date() + timedelta(days=due)
            return datetime.combine(day, datetime.min.time())
        if state in (anki.LEARNING, anki.RELEARNING):
            return datetime.fromtimestamp(due)
    except (OverflowError, OSError, ValueError):
        return moment
    return moment


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0
