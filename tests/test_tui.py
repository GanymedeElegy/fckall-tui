# -*- coding: utf-8 -*-
"""Интеграционные headless-тесты TUI (Textual Pilot) для всех 17 разделов и сценариев."""

import asyncio
import os
import sqlite3
import tempfile
import unittest

from fckall.web import app as web_app
from fckall.core import models
from fckall.tui import cli as tui_app
from fckall.services import (
    analysis as analysis_service,
    anki as anki_service,
    calendar as calendar_service,
    data as data_service,
    goals as goals_service,
    habits as habits_service,
    planning as planning_service,
)
from fckall.tui.app import FckAllTUI
from fckall.tui.navigation import SECTIONS


class TuiIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db = models.DB_PATH
        models.DB_PATH = os.path.join(self.tmp.name, "tui_test.db")
        models.init_db()

    def tearDown(self):
        models.DB_PATH = self.old_db
        self.tmp.cleanup()

    def _run(self, coro):
        return asyncio.run(coro)

    def test_all_17_sections_empty_db_80x24_and_120x36(self):
        async def _scenario(size):
            app = FckAllTUI(db_path=models.DB_PATH, no_splash=True)
            async with app.run_test(size=size) as pilot:
                await pilot.pause()
                for sec in SECTIONS:
                    app.switch_section(sec.id)
                    await pilot.pause()
                    self.assertEqual(app.active_section_id, sec.id)

        self._run(_scenario((80, 24)))
        self._run(_scenario((120, 36)))

    def test_splash_palette_help_and_modes(self):
        async def _scenario():
            # Запуск с заставкой, --no-color и --ascii
            app = FckAllTUI(
                db_path=models.DB_PATH,
                no_color=True,
                ascii_mode=True,
                no_splash=False,
            )
            async with app.run_test(size=(80, 24)) as pilot:
                await pilot.pause()
                self.assertEqual(len(app.screen_stack), 2)
                # Пропуск заставки любой клавишей
                await pilot.press("enter")
                await pilot.pause()
                self.assertEqual(len(app.screen_stack), 1)
                self.assertEqual(app.theme, "gruvbox-mono")

                # Палитра g -> выбор раздела "Настройки"
                await pilot.press("g")
                await pilot.pause()
                self.assertEqual(len(app.screen_stack), 2)
                await pilot.press("escape")
                await pilot.pause()
                self.assertEqual(len(app.screen_stack), 1)

                # Справка ?
                await pilot.press("?")
                await pilot.pause()
                self.assertEqual(len(app.screen_stack), 2)
                await pilot.press("escape")
                await pilot.pause()
                self.assertEqual(len(app.screen_stack), 1)

        self._run(_scenario())

    def test_end_to_end_daily_and_cross_web_compatibility(self):
        gid = goals_service.create_goal("Бег 10 км", "A", norm="40 мин", minimum="10 мин")
        hid = habits_service.create_habit("Пробежка", gid)
        calendar_service.create_block(0, "08:00", 45, "Пробежка", "A", "Парк", gid)
        did = anki_service.create_deck("Python")
        anki_service.create_card("WAL?", "Write-Ahead Logging", did)

        async def _scenario():
            app = FckAllTUI(db_path=models.DB_PATH, no_splash=True)
            async with app.run_test(size=(80, 24)) as pilot:
                await pilot.pause()
                # Отметка привычки ✔ на «Сегодня»
                await pilot.press("space")
                await pilot.pause()

                # Переход в Anki -> показать ответ -> оценить 3 Хорошо
                await pilot.press("4")
                await pilot.pause()
                self.assertEqual(app.active_section_id, "anki")
                await pilot.press("space")
                await pilot.pause()
                await pilot.press("3")
                await pilot.pause()

                # Переход в Группу 3 -> Отчёт без оценки -> быстрый факт ✔
                await pilot.press("f3")
                await pilot.pause()
                await pilot.press("6")
                await pilot.pause()
                self.assertEqual(app.active_section_id, "report")
                await pilot.press("y")
                await pilot.pause()

                # Переход в Группу 4 -> Настройки -> переключение темы t
                await pilot.press("f4")
                await pilot.pause()
                await pilot.press("3")
                await pilot.pause()
                self.assertEqual(app.active_section_id, "settings")
                await pilot.press("t")
                await pilot.pause()
                self.assertEqual(app.theme, "gruvbox-light")

        self._run(_scenario())

        # Перекрёстная проверка через Flask test_client: веб-версия видит все изменения TUI
        web_app.app.config["TESTING"] = True
        client = web_app.app.test_client()
        resp = client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Пробежка", html)
        self.assertIn('class="theme-light"', html)

        mark = models.query_one("SELECT mark FROM habit_marks WHERE habit_id=?", (hid,))
        self.assertEqual(mark["mark"], 1)
        revs = models.query("SELECT rating FROM card_reviews")
        self.assertEqual(len(revs), 1)
        self.assertEqual(revs[0]["rating"], 3)
        rep = models.query_one("SELECT mark FROM reports WHERE date=?", (models.today_str(),))
        self.assertEqual(rep["mark"], 1)

    def test_cli_db_conflicts_and_missing_path_rejected(self):
        # Взаимоисключающие --db и --app-db
        code = tui_app.main(["--db", models.DB_PATH, "--app-db"])
        self.assertEqual(code, 2)

        # Несуществующий явный путь не создаёт пустой файл
        missing = os.path.join(self.tmp.name, "nonexistent.db")
        code2 = tui_app.main(["--db", missing])
        self.assertEqual(code2, 2)
        self.assertFalse(os.path.exists(missing))

    def test_backup_and_excel_from_tui_view(self):
        goals_service.create_goal("Тест экспорт", "A")
        xlsx_out = os.path.join(self.tmp.name, "out.xlsx")
        tpl_out = os.path.join(self.tmp.name, "tpl.xlsx")
        db_out = os.path.join(self.tmp.name, "bak.db")

        data_service.export_excel_file(xlsx_out)
        data_service.template_excel_file(tpl_out)
        data_service.create_db_backup(db_out)

        self.assertTrue(os.path.isfile(xlsx_out))
        self.assertTrue(os.path.isfile(tpl_out))
        conn = sqlite3.connect(db_out)
        try:
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
