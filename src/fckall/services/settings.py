# -*- coding: utf-8 -*-
"""Доменный сервис пользовательских настроек."""

from fckall.core import models


def get_settings():
    return {
        "theme": models.get_setting("theme", "dark"),
        "morning_reminder": models.get_setting("morning_reminder", "07:00"),
        "evening_reminder": models.get_setting("evening_reminder", "21:00"),
        "report_recipient": models.get_setting("report_recipient", ""),
    }


def save_settings(theme="dark", morning_reminder="07:00", evening_reminder="21:00", report_recipient=""):
    clean_theme = theme if theme in ("dark", "light") else "dark"
    with models.transaction() as conn:
        for key, value in (
            ("theme", clean_theme),
            ("morning_reminder", str(morning_reminder or "07:00")),
            ("evening_reminder", str(evening_reminder or "21:00")),
            ("report_recipient", str(report_recipient or "").strip()),
        ):
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
    return get_settings()


def toggle_theme():
    current = models.get_setting("theme", "dark")
    next_theme = "light" if current == "dark" else "dark"
    models.set_setting("theme", next_theme)
    return next_theme
