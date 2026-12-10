# -*- coding: utf-8 -*-
"""Планировщик повторений в редакции Anki (классический SM-2).

Модуль ничего не знает о базе данных: на вход приходит состояние карточки
(словарь с полями из таблицы ``cards``), на выходе — новое состояние.
Так алгоритм можно проверять отдельно от Flask и SQLite.

Чем это отличается от «голого» SM-2 Супермемо:

* четыре оценки вместо 0–5 (Anki: «Снова», «Трудно», «Хорошо», «Легко»);
* шаги обучения в минутах: новая карточка не получает интервал в день,
  пока не пройдёт все шаги (по умолчанию 1 мин → 10 мин → 1 день);
* отдельные шаги переучивания после забывания;
* ease-фактор меняется на фиксированные шаги Anki: −0,20 за «Снова»,
  −0,15 за «Трудно», 0 за «Хорошо», +0,15 за «Легко», но не ниже 1,3;
* «Трудно» в обзоре даёт ``интервал × 1,2`` (и хотя бы +1 день),
  «Легко» — ``интервал × ease × 1,3``, «Хорошо» — ``интервал × ease``;
* модификатор интервала и верхняя граница интервала на колоду;
* после забывания интервал сбрасывается по доле от прежнего (по умолчанию
  до одного дня) и карточка уходит в переучивание.

Поведение сверено с описанием планировщика Anki (руководство Anki,
раздел «Deck Options»: learning steps, graduation interval, easy interval,
starting ease, easy bonus, hard interval, interval modifier, maximum
interval, new interval) и с логикой ``anki/schedv2.py`` (legacy SM-2).

Даты — локальные, без часовых поясов, в формате ``YYYY-MM-DD HH:MM:SS``.
Карточка обзора считается просроченной с начала календарного дня, как в
Anki с её границей суток.
"""

from datetime import date, datetime, timedelta

# Состояния карточки (CardType в Anki).
NEW = 0
LEARNING = 1
REVIEW = 2
RELEARNING = 3
STATE_LABELS = {NEW: "Новая", LEARNING: "Учится", REVIEW: "В обзоре", RELEARNING: "Переучивается"}

# Оценки (Button в Anki).
AGAIN = 1
HARD = 2
GOOD = 3
EASY = 4
RATINGS = (AGAIN, HARD, GOOD, EASY)
RATING_LABELS = {AGAIN: "Снова", HARD: "Трудно", GOOD: "Хорошо", EASY: "Легко"}
RATING_HINTS = {
    AGAIN: "не вспомнил",
    HARD: "вспомнил с трудом",
    GOOD: "вспомнил",
    EASY: "слишком легко",
}

STAMP = "%Y-%m-%d %H:%M:%S"

DEFAULT_SETTINGS = {
    "learn_steps": [1, 10],        # минуты до выпуска
    "relearn_steps": [10],         # минуты после забывания
    "graduating_interval": 1,      # дни: интервал выпуска
    "easy_interval": 4,            # дни: «Легко» на новой карточке
    "starting_ease": 2.5,
    "minimum_ease": 1.3,
    "easy_bonus": 1.3,
    "hard_factor": 1.2,
    "interval_modifier": 1.0,
    "maximum_interval": 36500,     # дни (100 лет, как в Anki)
    "lapse_multiplier": 0.0,       # доля прежнего интервала при забывании
    "new_per_day": 20,
    "reviews_per_day": 200,
}


def settings(**overrides):
    """Настройки планировщика: значения Anki по умолчанию плюс переопределения."""
    merged = {key: (list(value) if isinstance(value, list) else value)
              for key, value in DEFAULT_SETTINGS.items()}
    for key, value in overrides.items():
        if value is not None:
            merged[key] = value
    return merged


# ---------------------------------------------------------------------------
# Работа со временем
# ---------------------------------------------------------------------------
def now():
    """Текущий момент без микросекунд."""
    return datetime.now().replace(microsecond=0)


def stamp(moment):
    """Момент в том виде, в котором он хранится в базе."""
    return moment.strftime(STAMP)


def parse(value, fallback=None):
    """Разбирает дату из базы: полный момент или только день."""
    if isinstance(value, datetime):
        return value
    text = (value or "").strip()
    if not text:
        return fallback
    for pattern in (STAMP, "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, pattern)
        except ValueError:
            continue
    return fallback


def due_moment(card, fallback=None):
    """Момент следующего показа карточки (для новой — «сейчас»)."""
    moment = parse(card.get("due_at"))
    if moment is None:
        moment = parse(card.get("due_date"))
    return moment if moment is not None else fallback


def is_due(card, moment=None):
    """Пора ли показывать карточку."""
    if card.get("suspended"):
        return False
    moment = moment or now()
    due = due_moment(card, fallback=moment)
    return due <= moment


def state_of(card):
    """Состояние карточки числом (старые записи считаются новыми)."""
    try:
        return int(card.get("state") or NEW)
    except (TypeError, ValueError):
        return NEW


# ---------------------------------------------------------------------------
# Форматирование интервалов
# ---------------------------------------------------------------------------
def format_days(days):
    """Интервал в днях так, как его показывает Anki: 1 дн. · 3 мес. · 2 г."""
    days = max(1, int(round(days)))
    if days < 30:
        return f"{days} дн."
    if days < 365:
        return f"{max(1, round(days / 30))} мес."
    years = days / 365
    text = f"{years:.1f}".rstrip("0").rstrip(".").replace(".", ",")
    return f"{text} г."


def format_delay(state, moment=None):
    """Подпись к следующему показу по состоянию после ответа."""
    moment = moment or now()
    due = due_moment(state, fallback=moment)
    if state_of(state) in (LEARNING, RELEARNING):
        minutes = max(1, int(round((due - moment).total_seconds() / 60)))
        return f"{minutes} мин"
    return format_days(state.get("interval_days") or 1)


# ---------------------------------------------------------------------------
# Планирование
# ---------------------------------------------------------------------------
def _clamp(value, maximum):
    return max(1, min(int(round(value)), int(maximum)))


def _steps(conf, state):
    steps = conf["relearn_steps"] if state == RELEARNING else conf["learn_steps"]
    steps = [int(step) for step in steps if int(step) > 0]
    return steps or [1]


def _hard_delay(steps, step):
    """Задержка «Трудно» на шаге обучения: середина между шагами (как в Anki)."""
    index = min(max(step, 0), len(steps) - 1)
    if index + 1 < len(steps):
        return max(1, int(round((steps[index] + steps[index + 1]) / 2)))
    return max(1, int(round(steps[index] * 1.5)))


def _review_due(moment, interval):
    """Обзор показывается с начала календарного дня через interval дней."""
    day = moment.date() + timedelta(days=interval)
    return datetime.combine(day, datetime.min.time())


def _result(due, state, interval, ease, repetitions, lapses, step, reviewed):
    """Новое состояние карточки в виде набора полей таблицы ``cards``.

    ``due`` — уже посчитанный момент следующего показа: для обучающихся
    карточек это «сейчас + шаг», для обзора — начало дня через интервал.
    ``reviewed`` — момент ответа, он же записывается в ``last_reviewed``.
    """
    return {
        "state": state,
        "due_at": stamp(due),
        "due_date": due.date().isoformat(),
        "interval_days": int(interval),
        "ease_factor": round(float(ease), 2),
        "repetitions": int(repetitions),
        "lapses": int(lapses),
        "step": int(step),
        "last_reviewed": stamp(reviewed),
    }


def answer(card, rating, conf=None, moment=None):
    """Новое состояние карточки после ответа.

    ``card`` — словарь с полями ``state``, ``step``, ``interval_days``,
    ``ease_factor``, ``repetitions``, ``lapses``, ``due_at``. Возвращается
    словарь только с теми полями, которые нужно записать в базу.
    """
    if rating not in RATINGS:
        raise ValueError("Оценка должна быть 1 (Снова), 2 (Трудно), 3 (Хорошо) или 4 (Легко).")
    conf = conf or DEFAULT_SETTINGS
    moment = moment or now()

    state = state_of(card)
    ease = float(card.get("ease_factor") or conf["starting_ease"])
    interval = max(0, int(card.get("interval_days") or 0))
    repetitions = int(card.get("repetitions") or 0) + 1
    lapses = int(card.get("lapses") or 0)
    step = max(0, int(card.get("step") or 0))

    if state == REVIEW:
        return _answer_review(card, rating, conf, moment, ease, interval,
                              repetitions, lapses)
    return _answer_learning(rating, conf, moment, state, ease, interval,
                            repetitions, lapses, step)


def _answer_learning(rating, conf, moment, state, ease, interval,
                     repetitions, lapses, step):
    steps = _steps(conf, state)
    relearning = state == RELEARNING

    def graduated(days):
        days = _clamp(days, conf["maximum_interval"])
        return _result(_review_due(moment, days), REVIEW, days, ease,
                       repetitions, lapses, 0, moment)

    def waiting(minutes):
        # Для обучающихся карточек Anki считает срок в минутах, а не в днях.
        due = moment + timedelta(minutes=int(minutes))
        return _result(due, RELEARNING if relearning else LEARNING,
                       interval, ease, repetitions, lapses, step, moment)

    if rating == AGAIN:
        step = 0
        return waiting(steps[0])

    if rating == HARD:
        return waiting(_hard_delay(steps, step))

    if rating == GOOD:
        step += 1
        if step < len(steps):
            return waiting(steps[step])
        # Все шаги пройдены: выпуск. После переучивания возвращается
        # сокращённый интервал, у новой карточки — интервал выпуска.
        return graduated(interval if relearning else conf["graduating_interval"])

    # EASY: сразу в обзор, минуя шаги обучения.
    return graduated(interval if relearning else conf["easy_interval"])


def _answer_review(card, rating, conf, moment, ease, interval,
                   repetitions, lapses):
    interval = max(1, interval)

    if rating == AGAIN:
        lapses += 1
        ease = max(conf["minimum_ease"], round(ease - 0.20, 2))
        shortened = max(1, int(round(interval * float(conf["lapse_multiplier"]))))
        steps = _steps(conf, RELEARNING)
        return _result(moment + timedelta(minutes=steps[0]), RELEARNING,
                       shortened, ease, repetitions, lapses, 0, moment)

    if rating == HARD:
        ease = max(conf["minimum_ease"], round(ease - 0.15, 2))
        next_interval = max(interval + 1, interval * float(conf["hard_factor"]))
    elif rating == EASY:
        ease = round(ease + 0.15, 2)
        next_interval = interval * ease * float(conf["easy_bonus"])
    else:  # GOOD
        next_interval = interval * ease

    next_interval = next_interval * float(conf["interval_modifier"])
    days = max(interval + 1, _clamp(next_interval, conf["maximum_interval"]))
    days = _clamp(days, conf["maximum_interval"])
    return _result(_review_due(moment, days), REVIEW, days, ease,
                   repetitions, lapses, 0, moment)


def preview(card, conf=None, moment=None):
    """Подписи к четырём кнопкам: что станет с интервалом после ответа."""
    conf = conf or DEFAULT_SETTINGS
    moment = moment or now()
    labels = {}
    for rating in RATINGS:
        labels[rating] = format_delay(answer(card, rating, conf, moment), moment)
    return labels


def fresh_card(moment=None):
    """Состояние карточки, которую ещё не показывали."""
    moment = moment or now()
    return {
        "state": NEW,
        "due_at": stamp(moment),
        "due_date": moment.date().isoformat(),
        "interval_days": 0,
        "ease_factor": DEFAULT_SETTINGS["starting_ease"],
        "repetitions": 0,
        "lapses": 0,
        "step": 0,
        "last_reviewed": "",
    }


def next_day_start(card, moment=None):
    """Когда карточка станет доступной (для сортировки очереди)."""
    moment = moment or now()
    return due_moment(card, fallback=moment)


def queue_key(card, moment=None):
    """Порядок показа: сначала обучение, потом обзор, в конце новые (как в Anki)."""
    state = state_of(card)
    group = 0 if state in (LEARNING, RELEARNING) else 1 if state == REVIEW else 2
    due = next_day_start(card, moment)
    return (group, due.isoformat(), int(card.get("id") or 0))


def today_str():
    return date.today().isoformat()
