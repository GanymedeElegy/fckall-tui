# -*- coding: utf-8 -*-
"""Официальное ядро планировщика Anki.

Здесь нет самописной формулы: очередь, шаги обучения, выпуск, обзор,
переучивание, ease-фактор и подписи кнопок считает Rust-backend Anki
(пакет ``anki``). Рядом с SQLite приложения лежит отдельная коллекция
Anki (sidecar ``data.db.anki2``), куда карточки переносятся лениво.

Приложение остаётся источником вопросов/ответов и своих дневных лимитов,
а поля таблицы ``cards`` (state, due_at, interval_days, ease_factor,
repetitions, lapses, fsrs_json) — кэш состояния официальной карточки.
"""

import json
import os
import re
import threading
from datetime import date, datetime, timedelta

from anki.collection import Collection
from anki.notes import Note
from anki.scheduler_pb2 import CardAnswer

from fckall.core import anki

_RATING_TO_ANSWER = {
    anki.AGAIN: CardAnswer.AGAIN,
    anki.HARD: CardAnswer.HARD,
    anki.GOOD: CardAnswer.GOOD,
    anki.EASY: CardAnswer.EASY,
}
_RATING_TO_STATE = {
    anki.AGAIN: "again",
    anki.HARD: "hard",
    anki.GOOD: "good",
    anki.EASY: "easy",
}

_LOCK = threading.RLock()
_COLLECTION = None
_COLLECTION_KEY = None

_BIDI = dict.fromkeys(map(ord, "\u2066\u2067\u2068\u2069\u200e\u200f"), None)
_DELAY_RE = re.compile(r"([\d]+(?:[.,]\d+)?)\s*(mo|min|m|h|d|w|y)", re.IGNORECASE)


def close():
    """Закрывает открытую sidecar-коллекцию (например, при смене пути БД)."""
    global _COLLECTION, _COLLECTION_KEY
    with _LOCK:
        if _COLLECTION is not None:
            try:
                _COLLECTION.close()
            except Exception:
                pass
        _COLLECTION = None
        _COLLECTION_KEY = None


def collection(db_path):
    """Открытая коллекция Anki для указанной базы приложения (с блокировкой)."""
    global _COLLECTION, _COLLECTION_KEY
    key = os.path.abspath(db_path)
    with _LOCK:
        if _COLLECTION is not None and _COLLECTION_KEY == key:
            return _COLLECTION
        close()
        sidecar = key + ".anki2"
        parent = os.path.dirname(sidecar)
        if parent:
            os.makedirs(parent, exist_ok=True)
        _COLLECTION = Collection(sidecar)
        _COLLECTION_KEY = key
        return _COLLECTION


# ---------------------------------------------------------------------------
# Колоды и настройки
# ---------------------------------------------------------------------------
def _deck_name(deck):
    return (deck.get("name") if deck else None) or "Мои карточки"


def _ensure_deck(col, deck):
    name = _deck_name(deck)
    existing = col.decks.by_name(name)
    did = existing["id"] if existing else col.decks.id(name)
    if deck:
        _apply_deck_settings(col, did, deck)
    return did


def _apply_deck_settings(col, did, deck):
    """Переносит настройки колоды приложения в пресет этой колоды в Anki."""
    conf_id = col.decks.get(did)["conf"]
    using_default = conf_id == 1
    if using_default:
        conf = col.decks.add_config(f"SD: {deck.get('name') or did}",
                                    clone_from=col.decks.get_config(1))
        conf_id = conf["id"]
    else:
        conf = col.decks.get_config(conf_id)

    new = conf.setdefault("new", {})
    rev = conf.setdefault("rev", {})
    lapse = conf.setdefault("lapse", {})

    changed = False
    if deck.get("learn_steps"):
        steps = [float(x) for x in str(deck["learn_steps"]).replace(",", " ").split() if x.isdigit()]
        if steps and new.get("delays") != steps:
            new["delays"] = steps
            changed = True
    if deck.get("relearn_steps"):
        steps = [float(x) for x in str(deck["relearn_steps"]).replace(",", " ").split() if x.isdigit()]
        if steps and lapse.get("delays") != steps:
            lapse["delays"] = steps
            changed = True
    if deck.get("graduating_interval"):
        ints = list(new.get("ints") or [1, 4, 0])
        while len(ints) < 3:
            ints.append(0)
        if ints[0] != int(deck["graduating_interval"]):
            ints[0] = int(deck["graduating_interval"])
            new["ints"] = ints
            changed = True
    if deck.get("easy_interval"):
        ints = list(new.get("ints") or [1, 4, 0])
        while len(ints) < 3:
            ints.append(0)
        if ints[1] != int(deck["easy_interval"]):
            ints[1] = int(deck["easy_interval"])
            new["ints"] = ints
            changed = True
    if deck.get("new_per_day") is not None and new.get("perDay") != max(0, int(deck["new_per_day"])):
        new["perDay"] = max(0, int(deck["new_per_day"]))
        changed = True
    if deck.get("reviews_per_day") is not None and rev.get("perDay") != max(0, int(deck["reviews_per_day"])):
        rev["perDay"] = max(0, int(deck["reviews_per_day"]))
        changed = True
    if deck.get("maximum_interval") and rev.get("maxIvl") != int(deck["maximum_interval"]):
        rev["maxIvl"] = int(deck["maximum_interval"])
        changed = True
    if deck.get("interval_modifier") and abs(float(rev.get("ivlFct") or 1.0) - float(deck["interval_modifier"])) > 1e-9:
        rev["ivlFct"] = float(deck["interval_modifier"])
        changed = True

    if changed:
        col.decks.update_config(conf)
    if using_default:
        deck_dict = col.decks.get(did)
        deck_dict["conf"] = conf_id
        col.decks.save(deck_dict)


# ---------------------------------------------------------------------------
# Материализация карточек приложения в коллекцию Anki
# ---------------------------------------------------------------------------
def _link_card(db_path, app_id, anki_cid):
    from fckall.core import models
    models.execute("UPDATE cards SET anki_card_id = ? WHERE id = ?", (int(anki_cid), int(app_id)))


def _create_anki_card(col, did, card):
    model = col.models.by_name("Basic")
    if model is None:
        model = col.models.all()[0]
    note = Note(col, model)
    fields = [f["name"] for f in model["flds"]]
    note[fields[0]] = card.get("question") or ""
    if len(fields) > 1:
        note[fields[1]] = card.get("answer") or ""
    tags = [t for t in re.split(r"[\s,]+", str(card.get("tags") or "")) if t]
    note.tags = tags
    col.add_note(note, did)
    ids = col.card_ids_of_note(note.id)
    return ids[0] if ids else None


def _review_due_day(col, moment_date, due_date):
    target = due_date or moment_date
    return int(col.sched.today) + (target - moment_date).days


def _apply_app_state(col, anki_card, card, moment):
    """Переносит состояние из строки приложения в только что созданную карточку."""
    state = anki.state_of(card)
    if state == anki.NEW:
        if card.get("suspended"):
            col.sched.suspend_cards([anki_card.id])
        return
    moment = moment or anki.now()
    due = anki.due_moment(card, fallback=moment) or moment
    anki_card.reps = int(card.get("repetitions") or 0)
    anki_card.lapses = int(card.get("lapses") or 0)
    factor = int(round(float(card.get("ease_factor") or 2.5) * 1000))
    if state == anki.REVIEW:
        anki_card.type = 2
        anki_card.queue = 2
        anki_card.ivl = max(1, int(round(float(card.get("interval_days") or 1))))
        anki_card.factor = max(1300, factor)
        anki_card.due = _review_due_day(col, moment.date(), due.date())
        anki_card.left = 0
    else:
        anki_card.type = 3 if state == anki.RELEARNING else 1
        anki_card.queue = 1
        anki_card.ivl = max(0, int(card.get("interval_days") or 0))
        anki_card.factor = factor
        anki_card.due = int(due.timestamp())
        anki_card.left = max(0, int(card.get("step") or 0))
    col.update_card(anki_card)
    if card.get("suspended"):
        col.sched.suspend_cards([anki_card.id])


def ensure_card(col, card, deck=None, moment=None, db_path=None):
    """Возвращает официальную карточку Anki для строки cards (создаёт при необходимости)."""
    anki_cid = int(card.get("anki_card_id") or 0)
    if anki_cid:
        did = _ensure_deck(col, deck)
        try:
            return col.get_card(anki_cid)
        except Exception:
            anki_cid = 0

    did = _ensure_deck(col, deck)
    anki_cid = _create_anki_card(col, did, card)
    anki_card = col.get_card(anki_cid)
    _apply_app_state(col, anki_card, card, moment)
    if db_path and card.get("id"):
        _link_card(db_path, card["id"], anki_cid)
    return col.get_card(anki_cid)


# ---------------------------------------------------------------------------
# Состояние официальной карточки → поля приложения
# ---------------------------------------------------------------------------
def _memory_state(anki_card):
    try:
        memory = anki_card.memory_state
        if memory and memory.WhichOneof("kind"):
            return {
                "stability": float(getattr(memory, "stability", 0.0) or 0.0),
                "difficulty": float(getattr(memory, "difficulty", 0.0) or 0.0),
            }
    except Exception:
        pass
    return None


def _serialize_state(anki_card):
    return json.dumps({
        "engine": "anki",
        "anki_card_id": int(anki_card.id),
        "type": int(anki_card.type),
        "queue": int(anki_card.queue),
        "due": int(anki_card.due),
        "interval": int(anki_card.ivl),
        "ease_factor": int(anki_card.factor),
        "repetitions": int(anki_card.reps),
        "lapses": int(anki_card.lapses),
        "memory_state": _memory_state(anki_card),
    }, ensure_ascii=False)


def _state_fields(col, anki_card, moment):
    state = int(anki_card.type)
    if state == anki.NEW:
        due_at = ""
        due_date = ""
        interval = 0
    elif state == anki.REVIEW:
        day = _moment_date(moment) + timedelta(days=int(anki_card.due) - int(col.sched.today))
        due_date = day.isoformat()
        due_at = f"{due_date} 00:00:00"
        interval = max(0, int(anki_card.ivl))
    else:
        due_dt = datetime.fromtimestamp(int(anki_card.due))
        due_at = due_dt.strftime(anki.STAMP)
        due_date = due_dt.date().isoformat()
        interval = max(0, int(anki_card.ivl))
    return {
        "state": state,
        "step": max(0, int(anki_card.left)),
        "due_at": due_at,
        "due_date": due_date,
        "interval_days": interval,
        "ease_factor": round(float(anki_card.factor or 2500) / 1000.0, 2),
        "repetitions": int(anki_card.reps),
        "lapses": int(anki_card.lapses),
        "last_reviewed": moment.strftime(anki.STAMP),
        "fsrs_json": _serialize_state(anki_card),
        "anki_card_id": int(anki_card.id),
    }


def _moment_date(moment):
    return moment.date() if isinstance(moment, datetime) else date.today()


# ---------------------------------------------------------------------------
# Ответ и предпросмотр
# ---------------------------------------------------------------------------
def _scheduling_states(col, anki_cid):
    return col._backend.get_scheduling_states(int(anki_cid))


def answer(card, rating, deck=None, moment=None, db_path=None, fuzzing=True):
    """Ответ карточки официальным планировщиком Anki."""
    if rating not in anki.RATINGS:
        raise ValueError("Оценка должна быть 1–4.")
    moment = moment or anki.now()
    with _LOCK:
        col = collection(db_path)
        anki_card = ensure_card(col, card, deck, moment, db_path)
        states = _scheduling_states(col, anki_card.id)
        chosen = getattr(states, _RATING_TO_STATE[rating])
        answer_obj = CardAnswer(
            card_id=int(anki_card.id),
            current_state=states.current,
            new_state=chosen,
            rating=_RATING_TO_ANSWER[rating],
            answered_at_millis=int(moment.timestamp() * 1000),
            milliseconds_taken=0,
        )
        col.sched.answer_card(answer_obj)
        updated = col.get_card(anki_card.id)
        return _state_fields(col, updated, moment)


def _format_official_delay(raw, max_days_interval=True):
    """«10m» / «1d» / «2mo» из Anki → привычная подпись приложения."""
    text = str(raw or "").translate(_BIDI).strip()
    matches = _DELAY_RE.findall(text)
    if not matches:
        return text or "—"
    total_seconds = 0.0
    for number, unit in matches:
        value = float(number.replace(",", "."))
        unit = unit.lower()
        factor = {
            "m": 60,
            "min": 60,
            "h": 3600,
            "d": 86400,
            "w": 604800,
            "mo": 2592000,
            "y": 31536000,
        }.get(unit, 60)
        total_seconds += value * factor
    if total_seconds < 3600:
        return f"{max(1, int(round(total_seconds / 60)))} мин"
    if total_seconds < 86400:
        return f"{max(1, int(round(total_seconds / 3600)))} ч"
    return anki.format_days(max(1, int(round(total_seconds / 86400))))


def reset_card(card, deck=None, moment=None, db_path=None):
    """Сбрасывает карточку в «новую» официальным API Anki."""
    with _LOCK:
        col = collection(db_path)
        anki_cid = int(card.get("anki_card_id") or 0)
        if not anki_cid:
            return
        try:
            col.get_card(anki_cid)
        except Exception:
            return
        col.sched.reset_cards([anki_cid])


def delete_card(card, db_path=None):
    """Удаляет карточку и осиротевшую заметку из официальной коллекции."""
    with _LOCK:
        col = collection(db_path)
        anki_cid = int(card.get("anki_card_id") or 0)
        if not anki_cid:
            return
        try:
            col.remove_cards_and_orphaned_notes([anki_cid])
        except Exception:
            pass


def preview(card, deck=None, moment=None, db_path=None, fuzzing=False):
    """Подписи четырёх кнопок, посчитанные официальным ядром Anki."""
    moment = moment or anki.now()
    with _LOCK:
        col = collection(db_path)
        anki_card = ensure_card(col, card, deck, moment, db_path)
        states = _scheduling_states(col, anki_card.id)
        described = list(col.sched.describe_next_states(states))
        labels = {}
        for index, rating in enumerate(anki.RATINGS):
            raw = described[index] if index < len(described) else ""
            labels[rating] = _format_official_delay(raw)
        return labels
