#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Точка входа полноэкранного TUI-приложения «F#CK ALL — Супер-дисциплина»."""

import argparse
import os
import sys

from fckall.core import models


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fckall-tui",
        description="F#CK ALL — Супер-дисциплина (полноэкранный ретро-TUI в теме Gruvbox)",
    )
    parser.add_argument(
        "--db",
        metavar="PATH",
        default=None,
        help="Явный путь к файлу базы данных SQLite (взаимоисключающе с --app-db).",
    )
    parser.add_argument(
        "--app-db",
        action="store_true",
        help="Автоматически открыть базу данных установленного macOS .app (через SDProjectPath в Info.plist).",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Монохромный режим без цветных акцентов (также включается при NO_COLOR=1).",
    )
    parser.add_argument(
        "--ascii",
        action="store_true",
        help="Использовать безопасные ASCII-символы вместо Unicode-псевдографики и ✔/✘.",
    )
    parser.add_argument(
        "--no-splash",
        action="store_true",
        help="Пропустить экран приветствия при запуске.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        resolved_db = models.resolve_db_path(
            db_path=args.db,
            app_db=args.app_db,
        )
    except models.DatabasePathError as exc:
        print(f"Ошибка выбора базы данных: {exc}", file=sys.stderr)
        return 2

    models.DB_PATH = resolved_db
    print(f"[F#CK ALL TUI] База данных: {resolved_db}")

    try:
        models.init_db()
    except Exception as exc:
        print(f"Ошибка инициализации базы данных ({resolved_db}): {exc}", file=sys.stderr)
        return 1

    no_color = bool(args.no_color or os.environ.get("NO_COLOR"))
    if no_color:
        os.environ["NO_COLOR"] = "1"

    from fckall.tui.app import FckAllTUI

    app = FckAllTUI(
        db_path=resolved_db,
        no_color=no_color,
        ascii_mode=bool(args.ascii),
        no_splash=bool(args.no_splash),
    )

    try:
        app.run()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            models.wal_checkpoint("PASSIVE")
        except Exception:
            pass

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
