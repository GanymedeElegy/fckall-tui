# -*- coding: utf-8 -*-
"""Расчёты дневника сна. Не зависят от базы данных и веб-слоя.

Ночь относится к дате подъёма. Время в постели считается от момента,
когда человек лёг, до момента, когда встал; общее время сна — за вычетом
времени засыпания и пробуждений внутри ночи.
"""

from datetime import date, datetime, time, timedelta
from statistics import median

MIN_WINDOW_MIN = 360          # самостоятельный протокол не сокращает окно ниже 6 часов
MAX_WINDOW_MIN = 720
MIN_NIGHT_MIN = 120
MAX_NIGHT_MIN = 16 * 60
WINDOW_INCREMENT = 15


def clock(value):
    """Строка ЧЧ:ММ → минуты от полуночи."""
    try:
        hours, minutes = str(value).strip().split(":")
        hours, minutes = int(hours), int(minutes)
    except (ValueError, AttributeError):
        raise ValueError("время должно быть в формате ЧЧ:ММ")
    if not (0 <= hours <= 23 and 0 <= minutes <= 59):
        raise ValueError("такого времени не существует")
    return hours * 60 + minutes


def clock_text(minutes):
    minutes = int(minutes) % (24 * 60)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def shifted(text, delta):
    return clock_text(clock(text) + delta)


def night(wake_date, bed_time, wake_time, latency_min, night_wake_min):
    """Проверяет запись и считает длительность сна и эффективность."""
    bed, wake = clock(bed_time), clock(wake_time)
    in_bed = (wake - bed) % (24 * 60)
    if not (MIN_NIGHT_MIN <= in_bed <= MAX_NIGHT_MIN):
        raise ValueError("время в постели должно быть от 2 до 16 часов")
    try:
        latency = int(latency_min)
        waso = int(night_wake_min)
    except (TypeError, ValueError):
        raise ValueError("время засыпания и пробуждений указывается в минутах")
    if not (0 <= latency <= in_bed) or not (0 <= waso <= in_bed):
        raise ValueError("засыпание и пробуждения не могут быть длиннее ночи")
    asleep = in_bed - latency - waso
    if asleep < 30:
        raise ValueError("общее время сна получается меньше 30 минут — проверьте запись")
    return {
        "wake_date": wake_date.isoformat() if isinstance(wake_date, date) else str(wake_date),
        "in_bed_min": in_bed,
        "asleep_min": asleep,
        "efficiency": round(asleep / in_bed * 100),
    }


def _value(row, key, fallback=None):
    try:
        return row[key]
    except (KeyError, IndexError):
        return fallback


def night_from_row(row):
    """Расчёт по сохранённой записи; неполные старые данные не роняют экран."""
    try:
        return night(row["wake_date"], row["bed_time"], row["wake_time"],
                     row["sleep_latency_min"], row["night_wake_min"])
    except (ValueError, KeyError, TypeError):
        return None


def seven_day_summary(rows, reference=None):
    """Сводка по последним семи записям до reference включительно.

    rows — записи, отсортированные по дате подъёма. Медиана устойчива
    к одной выбивающейся ночи; пропуски не заполняются нулями.
    """
    ordered = sorted(rows, key=lambda row: row["wake_date"])
    if reference is not None:
        ordered = [row for row in ordered if row["wake_date"] <= str(reference)]
    week = ordered[-7:]
    calculated = [(row, night_from_row(row)) for row in week]
    calculated = [(row, value) for row, value in calculated if value]
    if not calculated:
        return {"nights": 0, "complete": False}
    values = [value for _, value in calculated]
    wake_offsets = []
    anchor = min(clock(row["wake_time"]) for row, _ in calculated)
    for row, _ in calculated:
        offset = (clock(row["wake_time"]) - anchor + 12 * 60) % (24 * 60) - 12 * 60
        wake_offsets.append(offset)
    sleepiness = [int(row["sleepiness"]) for row, _ in calculated
                  if _value(row, "sleepiness") is not None]
    return {
        "nights": len(values),
        "complete": len(values) == 7,
        "in_bed_min": round(median(v["in_bed_min"] for v in values)),
        "asleep_min": round(median(v["asleep_min"] for v in values)),
        "latency_min": round(median(int(row["sleep_latency_min"]) for row, _ in calculated)),
        "waso_min": round(median(int(row["night_wake_min"]) for row, _ in calculated)),
        "efficiency": round(median(v["efficiency"] for v in values)),
        "wake_spread_min": max(wake_offsets) - min(wake_offsets),
        "sleepiness": round(median(sleepiness), 1) if sleepiness else None,
    }


def schedule(target_wake_time, window_min):
    """Границы окна сна: подъём задан, отход ко сну считается назад."""
    wake = clock(target_wake_time)
    return {"wake": clock_text(wake), "bed": clock_text(wake - window_min)}


def initial_window(rows, minimum=MIN_WINDOW_MIN, maximum=MAX_WINDOW_MIN):
    """Стартовое окно по медиане фактического сна + 30 минут на засыпание."""
    values = [night_from_row(row) for row in rows[-14:]]
    values = [value for value in values if value]
    if len(values) < 14:
        raise ValueError("для старта нужно не меньше 14 заполненных ночей")
    base = round(median(v["asleep_min"] for v in values)) + 30
    base = max(minimum, min(maximum, base))
    return ((base + 7) // 15) * 15


def review_window(rows, current_window, min_window=MIN_WINDOW_MIN,
                  max_window=MAX_WINDOW_MIN):
    """Предложение на неделю. Ничего не меняет без подтверждения человека.

    Возвращает (новое_окно, причина). Порог 85/90% — ориентир из практики
    ограничения сна, а не назначение лечения.
    """
    values = [night_from_row(row) for row in rows]
    values = [value for value in values if value]
    if len(values) < 6:
        return current_window, "Недостаточно данных: нужно минимум 6 заполненных ночей после изменения окна."
    efficiency = median(v["efficiency"] for v in values)
    sleepy = [int(row["sleepiness"]) for row in rows
              if _value(row, "sleepiness") is not None]
    if sleepy and median(sleepy) >= 4:
        if current_window < max_window:
            return min(max_window, current_window + 30), (
                "Сонливость высокая: окно расширено, сокращение сейчас небезопасно.")
        return current_window, "Сонливость высокая: окно не сокращается, стоит обсудить сон с врачом."
    if efficiency >= 90 and current_window < max_window:
        return min(max_window, current_window + WINDOW_INCREMENT), (
            f"Эффективность сна {efficiency}%: можно добавить 15 минут в постели.")
    if efficiency < 85 and current_window > min_window:
        return max(min_window, current_window - WINDOW_INCREMENT), (
            f"Эффективность сна {efficiency}%: окно можно уменьшить на 15 минут, но не ниже 6 часов.")
    if efficiency < 85 and current_window <= min_window:
        return current_window, "Эффективность ниже 85%, но достигнут безопасный минимум 6 часов."
    return current_window, f"Эффективность сна {efficiency}%: изменений не требуется."
