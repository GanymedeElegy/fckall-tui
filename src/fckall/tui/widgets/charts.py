# -*- coding: utf-8 -*-
"""Терминальные ASCII/Unicode-графики и гистограммы (Восстановление и Энерго-аудит)."""

from fckall.tui.symbols import Symbols


def sparkline(values: list[float | None], sym: Symbols) -> str:
    """Строит компактный спарклайн из числового ряда."""
    clean = [v for v in values if v is not None]
    if not clean:
        return "(нет данных)"
    lo, hi = min(clean), max(clean)
    chars = sym.spark
    span = hi - lo
    out = []
    for v in values:
        if v is None:
            out.append(sym.empty)
        elif span == 0:
            out.append(chars[len(chars) // 2])
        else:
            idx = int(round((v - lo) / span * (len(chars) - 1)))
            idx = max(0, min(len(chars) - 1, idx))
            out.append(chars[idx])
    return "".join(out)


def horizontal_bar(value: float, max_value: float, width: int, sym: Symbols) -> str:
    """Строит горизонтальную полосу фиксированной ширины."""
    if max_value <= 0:
        return sym.bar_empty * width
    ratio = max(0.0, min(1.0, value / max_value))
    filled = int(round(ratio * width))
    return sym.bar_full * filled + sym.bar_empty * (width - filled)
