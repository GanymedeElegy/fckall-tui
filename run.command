#!/bin/bash
# Двойной клик запускает локальный сервер и открывает браузер.
cd "$(dirname "$0")" || exit 1
export PATH="/usr/local/bin:/opt/homebrew/bin:$PATH"

PY=.venv/bin/python
if ! "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
    if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
        echo 'Нужен Python 3.10 или новее.' >&2
        exit 1
    fi
    echo 'Создаю виртуальное окружение (.venv)…'
    python3 -m venv .venv || exit 1
fi

# Flask 3.1+ проверяет, что запрос пришёл на локальный адрес (TRUSTED_HOSTS).
if ! "$PY" -c 'from importlib.metadata import version
import certifi, fckall, icalendar, openpyxl, recurring_ical_events, zstandard
from flask import Flask
assert tuple(map(int, version("Flask").split(".")[:2])) >= (3, 1)' 2>/dev/null; then
    echo 'Устанавливаю недостающие зависимости…'
    if [ -d wheels ]; then
        "$PY" -m pip install --no-index --find-links wheels -r requirements.txt || exit 1
        "$PY" -m pip install --no-build-isolation --no-deps -e . || exit 1
    else
        "$PY" -m pip install --disable-pip-version-check -r requirements.txt || exit 1
        "$PY" -m pip install --disable-pip-version-check --no-build-isolation --no-deps -e . || exit 1
    fi
fi

export PYTHONPATH="$(pwd)/src${PYTHONPATH:+:$PYTHONPATH}"
printf '\nЛокальный журнал: http://localhost:5000\nДля остановки нажмите Ctrl+C.\n\n'
exec "$PY" -m fckall.web.app --open-browser
