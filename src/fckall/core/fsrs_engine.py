# -*- coding: utf-8 -*-
"""Мост к официальной библиотеке FSRS (open-spaced-repetition, FSRS-6).

Интервалы и состояние памяти считает пакет ``fsrs``. Здесь только перевод
между его Card и полями таблицы cards. Это ядро FSRS, а не весь планировщик
Anki: очередь, границы учебных суток и лимиты остаются в приложении.
"""

import json
from datetime import datetime, timedelta, timezone

from fsrs import Card, Rating, Scheduler, State

from fckall.core import anki

STATE_TO_APP = {State.Learning: anki.LEARNING, State.Review: anki.REVIEW,
                State.Relearning: anki.RELEARNING}
APP_TO_STATE = {anki.LEARNING: State.Learning, anki.REVIEW: State.Review,
                anki.RELEARNING: State.Relearning}


def _utc(moment):
    return moment.astimezone(timezone.utc)


def _from_stored(text, fallback):
    parsed = anki.parse(text)
    return _utc(parsed) if parsed else fallback


def _scheduler(conf, fuzzing=True):
    conf = conf or anki.DEFAULT_SETTINGS
    steps = tuple(timedelta(minutes=int(m)) for m in (conf.get("learn_steps") or [1, 10]))
    relearn = tuple(timedelta(minutes=int(m)) for m in (conf.get("relearn_steps") or [10]))
    return Scheduler(
        desired_retention=0.9,
        learning_steps=steps or (timedelta(minutes=1),),
        relearning_steps=relearn or (timedelta(minutes=10),),
        maximum_interval=int(conf.get("maximum_interval") or 36500),
        enable_fuzzing=fuzzing,
    )


def _load(card, now):
    raw = card.get("fsrs_json") or ""
    if raw:
        try:
            data = json.loads(raw)
            return Card(
                card_id=int(card.get("id") or data.get("card_id") or 1),
                state=State(data["state"]),
                step=data.get("step"),
                stability=data.get("stability"),
                difficulty=data.get("difficulty"),
                due=datetime.fromisoformat(data["due"]).astimezone(timezone.utc),
                last_review=(datetime.fromisoformat(data["last_review"]).astimezone(timezone.utc)
                             if data.get("last_review") else None),
            ), True
        except (ValueError, KeyError, TypeError):
            pass

    app_state = anki.state_of(card)
    due = _from_stored(card.get("due_at") or card.get("due_date") or "", now)
    if app_state == anki.NEW:
        return Card(card_id=int(card.get("id") or 1), due=now), False
    state = APP_TO_STATE.get(app_state, State.Review)
    interval = max(1, int(card.get("interval_days") or 1))
    last = _from_stored(card.get("last_reviewed") or "", now - timedelta(days=interval))
    return Card(
        card_id=int(card.get("id") or 1),
        state=state,
        step=max(0, int(card.get("step") or 0)),
        stability=float(interval) if state != State.Learning else None,
        difficulty=5.0 if state != State.Learning else None,
        due=due,
        last_review=last,
    ), False


def _dump(card):
    return json.dumps({
        "card_id": card.card_id,
        "state": card.state.value,
        "step": card.step,
        "stability": card.stability,
        "difficulty": card.difficulty,
        "due": card.due.astimezone(timezone.utc).isoformat(),
        "last_review": card.last_review.astimezone(timezone.utc).isoformat() if card.last_review else None,
    }, ensure_ascii=False)


def answer(card, rating, conf=None, moment=None, fuzzing=True):
    """Ответ карточки. Возвращает поля cards плюс сериализованное состояние FSRS."""
    if rating not in anki.RATINGS:
        raise ValueError("Оценка должна быть 1–4.")
    moment = moment or datetime.now()
    now = _utc(moment)
    current, _ = _load(card, now)
    scheduler = _scheduler(conf, fuzzing=fuzzing)
    updated, _log = scheduler.review_card(current, Rating(int(rating)), now)

    if updated.due <= now + timedelta(days=1):
        interval = 0
    else:
        interval = max(1, int((updated.due - now).total_seconds() // 86400))
    previous_state = anki.state_of(card)
    lapses = int(card.get("lapses") or 0)
    if previous_state == anki.REVIEW and int(rating) == anki.AGAIN:
        lapses += 1

    due_local = updated.due.astimezone()
    return {
        "state": STATE_TO_APP[updated.state],
        "step": int(updated.step or 0),
        "due_at": due_local.strftime(anki.STAMP),
        "due_date": due_local.date().isoformat(),
        "interval_days": interval,
        "ease_factor": round(float(card.get("ease_factor") or 2.5), 2),
        "repetitions": int(card.get("repetitions") or 0) + 1,
        "lapses": lapses,
        "last_reviewed": moment.strftime(anki.STAMP),
        "fsrs_json": _dump(updated),
    }


def preview(card, conf=None, moment=None):
    """Детерминированные подписи кнопок без случайного fuzz."""
    moment = moment or datetime.now()
    labels = {}
    for rating in anki.RATINGS:
        result = answer(card, rating, conf, moment, fuzzing=False)
        due = anki.parse(result["due_at"])
        seconds = max(0, int((due - moment).total_seconds()))
        if result["state"] == anki.REVIEW and seconds >= 86400:
            labels[rating] = anki.format_days(max(1, round(seconds / 86400)))
        elif seconds < 3600:
            labels[rating] = f"{max(1, round(seconds / 60))} мин"
        elif seconds < 86400:
            labels[rating] = f"{max(1, round(seconds / 3600))} ч"
        else:
            labels[rating] = anki.format_days(max(1, round(seconds / 86400)))
    return labels
