# -*- coding: utf-8 -*-
"""Доменный сервис карточек Anki (SM-2, колоды, импорт .apkg/.colpkg/.anki2)."""

import os

from fckall.core import anki
from fckall.core import anki_core
from fckall.core import card_presenter
from fckall.core import anki_import
from fckall.core import anki_media
from fckall.core import models
from fckall.services.errors import NotFoundError, ValidationError


def get_anki_state(deck_id=None):
    deck = None
    if deck_id is not None:
        row = models.query_one("SELECT * FROM decks WHERE id = ?", (deck_id,))
        if row is None:
            raise NotFoundError("Колода не найдена.")
        deck = dict(row)
    due = models.due_cards(deck_id)
    previews = models.card_previews_for(due)
    queue = [
        {
            **card,
            "previews": previews.get(card["id"], {}),
            "front": card_presenter.front(card.get("question") or ""),
            "back": card_presenter.back(card.get("answer") or ""),
        }
        for card in due
    ]
    total_cards = models.query_one("SELECT COUNT(*) AS c FROM cards")["c"]
    return {
        "decks": models.deck_overview(),
        "deck": deck,
        "deck_id": deck_id,
        "queue": queue,
        "due_count": len(due),
        "ratings": anki.RATINGS,
        "rating_labels": anki.RATING_LABELS,
        "rating_hints": anki.RATING_HINTS,
        "state_labels": anki.STATE_LABELS,
        "stats": models.card_stats(30),
        "total_cards": total_cards,
    }


def list_deck_cards(deck_id=None, limit=200):
    """Возвращает карточки колоды (или все карточки) для просмотра/сброса/удаления в TUI."""
    if deck_id is not None:
        return models.query(
            "SELECT c.*, d.name AS deck_name FROM cards c "
            "LEFT JOIN decks d ON d.id = c.deck_id "
            "WHERE c.deck_id = ? ORDER BY c.id DESC LIMIT ?",
            (deck_id, limit),
        )
    return models.query(
        "SELECT c.*, d.name AS deck_name FROM cards c "
        "LEFT JOIN decks d ON d.id = c.deck_id "
        "ORDER BY c.id DESC LIMIT ?",
        (limit,),
    )


def create_card(question, answer, deck_id=None):
    q = (question or "").strip()
    a = (answer or "").strip()
    target_deck = deck_id or models.ensure_deck()
    if not q or not a:
        raise ValidationError("Карточка не добавлена: нужны и вопрос, и ответ.")
    card_id = models.add_card(q, a, target_deck)
    return {"card_id": card_id, "deck_id": target_deck}


def delete_card(card_id):
    """Удаляет карточку и её историю повторений. Возвращает прежний deck_id или None."""
    row = models.query_one("SELECT * FROM cards WHERE id = ?", (card_id,))
    if row is not None:
        anki_core.delete_card(dict(row), db_path=models.DB_PATH)
    with models.transaction() as conn:
        card = conn.execute("SELECT deck_id FROM cards WHERE id = ?", (card_id,)).fetchone()
        conn.execute("DELETE FROM card_reviews WHERE card_id = ?", (card_id,))
        conn.execute("DELETE FROM cards WHERE id = ?", (card_id,))
        return card["deck_id"] if card else None


def reset_card(card_id):
    """Сбрасывает прогресс карточки в состояние новая (state=0)."""
    row = models.query_one("SELECT * FROM cards WHERE id = ?", (card_id,))
    if row is None:
        raise NotFoundError("Карточка не найдена.")
    anki_core.reset_card(dict(row), db_path=models.DB_PATH)
    with models.transaction() as conn:
        conn.execute(
            "UPDATE cards SET state=0, step=0, interval_days=0, ease_factor=2.5, "
            "repetitions=0, lapses=0, due_at='', due_date='', last_reviewed='', fsrs_json='' WHERE id=?",
            (card_id,),
        )


def create_deck(name, new_per_day=20):
    clean = (name or "").strip()
    if not clean:
        raise ValidationError("Укажите название колоды.")
    deck_id = models.ensure_deck(clean)
    if new_per_day is not None:
        update_deck_settings(deck_id, new_per_day=new_per_day)
    return deck_id


def delete_deck(deck_id):
    for row in models.query("SELECT * FROM cards WHERE deck_id = ?", (deck_id,)):
        anki_core.delete_card(dict(row), db_path=models.DB_PATH)
    models.delete_deck(deck_id)


def update_deck_settings(deck_id, **raw_settings):
    deck = models.query_one("SELECT id FROM decks WHERE id = ?", (deck_id,))
    if deck is None:
        raise NotFoundError("Колода не найдена.")

    limits = {}
    int_bounds = (
        ("new_per_day", 0, 999),
        ("reviews_per_day", 0, 9999),
        ("graduating_interval", 1, 36500),
        ("easy_interval", 1, 36500),
        ("maximum_interval", 1, 36500),
    )
    for field, low, high in int_bounds:
        if field in raw_settings and raw_settings[field] not in (None, ""):
            try:
                value = int(raw_settings[field])
            except (TypeError, ValueError):
                continue
            limits[field] = min(max(value, low), high)

    if "interval_modifier" in raw_settings and raw_settings["interval_modifier"] not in (None, ""):
        try:
            modifier = float(raw_settings["interval_modifier"])
        except (TypeError, ValueError):
            modifier = None
        if modifier is not None:
            limits["interval_modifier"] = min(max(modifier, 0.1), 5.0)

    for field in ("learn_steps", "relearn_steps"):
        if field in raw_settings and raw_settings[field] is not None:
            steps = [
                piece
                for piece in str(raw_settings[field]).replace(",", " ").split()
                if piece.isdigit()
            ]
            limits[field] = " ".join(steps[:5])

    if limits:
        assignments = ", ".join(f"{field} = ?" for field in limits)
        models.execute(
            f"UPDATE decks SET {assignments} WHERE id = ?",
            (*limits.values(), deck_id),
        )
    return limits


def review_card(card_id, rating=None, quality=None):
    card = models.query_one("SELECT * FROM cards WHERE id = ?", (card_id,))
    if not card:
        raise NotFoundError("Карточка не найдена.")

    resolved_rating = rating
    if resolved_rating is None and quality is not None:
        resolved_rating = {0: 1, 1: 1, 2: 2, 3: 3, 4: 3, 5: 4}.get(quality)
    if resolved_rating not in (1, 2, 3, 4):
        raise ValidationError("Оценка: 1 Снова, 2 Трудно, 3 Хорошо, 4 Легко.")

    labels = models.card_previews(dict(card))
    result = models.grade_card(card_id, resolved_rating)
    if result is None:
        raise NotFoundError("Карточка не найдена.")
    return {
        **result,
        "label": labels.get(resolved_rating) or anki.format_delay(result),
        "rating": resolved_rating,
    }


def import_apkg_bytes(raw_bytes, filename):
    if not filename or not str(filename).strip():
        raise ValidationError("Колода не загружена: выберите файл .apkg, .colpkg или .anki2.")
    try:
        parsed = anki_import.read(raw_bytes, filename, media_dir=anki_media.directory(models.DB_PATH))
    except anki_import.AnkiImportError as exc:
        raise ValidationError(f"Колода не загружена: {exc}") from exc

    added = skipped = 0
    first_deck = None
    for deck in parsed:
        deck_id, deck_added, deck_skipped = models.import_deck(
            deck["name"], deck["cards"], filename
        )
        first_deck = first_deck or deck_id
        added += deck_added
        skipped += deck_skipped

    return {
        "added": added,
        "skipped": skipped,
        "first_deck": first_deck,
        "decks_count": len(parsed),
        "media_count": sum(
            bool(anki_media.TOKEN.search(card['question']) or anki_media.TOKEN.search(card['answer']))
            for deck in parsed for card in deck['cards']
        ),
    }


def import_apkg_file(path):
    abs_path = os.path.abspath(os.path.expanduser(str(path)))
    if not os.path.isfile(abs_path):
        raise ValidationError(f"Файл не найден: {abs_path}")
    with open(abs_path, "rb") as fh:
        raw = fh.read()
    return import_apkg_bytes(raw, os.path.basename(abs_path))
