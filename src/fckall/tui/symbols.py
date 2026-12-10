# -*- coding: utf-8 -*-
"""Символы интерфейса с безопасным ASCII-фолбэком (--ascii)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Symbols:
    ok: str
    miss: str
    empty: str
    bullet: str
    arrow: str
    sep: str
    bar_full: str
    bar_mid: str
    bar_empty: str
    check_on: str
    check_off: str
    warn: str
    spark: str


UNICODE_SYMBOLS = Symbols(
    ok="✔",
    miss="✘",
    empty="·",
    bullet="▪",
    arrow="→",
    sep="│",
    bar_full="█",
    bar_mid="▓",
    bar_empty="░",
    check_on="[✔]",
    check_off="[ ]",
    warn="▲",
    spark="▁▂▃▄▅▆▇█",
)

ASCII_SYMBOLS = Symbols(
    ok="[+]",
    miss="[x]",
    empty=".",
    bullet="*",
    arrow="->",
    sep="|",
    bar_full="#",
    bar_mid="=",
    bar_empty="-",
    check_on="[x]",
    check_off="[ ]",
    warn="!",
    spark="._-:=+*#",
)


def get_symbols(ascii_mode: bool = False) -> Symbols:
    return ASCII_SYMBOLS if ascii_mode else UNICODE_SYMBOLS
