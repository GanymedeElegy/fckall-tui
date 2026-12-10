# -*- coding: utf-8 -*-
"""Юнит- и интеграционные тесты общего слоя services/ и надёжности SQLite WAL."""

import ast
import multiprocessing
import os
import plistlib
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta

from fckall.core import models
from fckall.services import (
    analysis as analysis_service,
    anki as anki_service,
    calendar as calendar_service,
    dashboard as dashboard_service,
    data as data_service,
    goals as goals_service,
    habits as habits_service,
    planning as planning_service,
    settings as settings_service,
)
from fckall.services.errors import ConflictError, NotFoundError, ValidationError


def _mp_worker_write(db_path, worker_id, count):
    """Дочерний процесс для проверки многопроцессного чтения/записи в WAL."""
    models.DB_PATH = db_path
    for i in range(count):
        habits_service.create_habit(f"mp-{worker_id}-{i}")
        # Параллельное чтение
        _ = habits_service.get_tracker_state()


def _mp_worker_hold_lock(db_path, ready_q, release_evt):
    """Удерживает write-lock в другом процессе для симуляции SQLITE_BUSY."""
    conn = sqlite3.connect(db_path, timeout=0.1)
    conn.execute("BEGIN IMMEDIATE")
    conn.execute("INSERT INTO settings (key, value) VALUES ('_lock_test', '1')")
    ready_q.put(True)
    release_evt.wait(timeout=5)
    conn.rollback()
    conn.close()


class ServicesIsolationTest(unittest.TestCase):
    """Проверяет, что слой services/ полностью независим от Flask."""

    def test_no_flask_imports_in_services(self):
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        services_dir = os.path.join(project_root, "src", "fckall", "services")
        py_files = [
            os.path.join(services_dir, f)
            for f in os.listdir(services_dir)
            if f.endswith(".py")
        ]
        self.assertTrue(len(py_files) >= 8)
        for path in py_files:
            with open(path, "r", encoding="utf-8") as fh:
                tree = ast.parse(fh.read(), filename=path)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertFalse(
                            alias.name == "flask" or alias.name.startswith("flask."),
                            f"Запрещённый импорт flask в {path}",
                        )
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    self.assertFalse(
                        mod == "flask" or mod.startswith("flask."),
                        f"Запрещённый from-импорт flask в {path}",
                    )


class SqliteReliabilityTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db = models.DB_PATH
        models.DB_PATH = os.path.join(self.tmp.name, "test.db")
        models.init_db()

    def tearDown(self):
        models.DB_PATH = self.old_db
        self.tmp.cleanup()

    def test_pragmas_wal_synchronous_full_busy_timeout(self):
        status = models.check_wal_status()
        self.assertEqual(status["journal_mode"], "wal")
        self.assertEqual(status["synchronous"], 2)  # FULL
        self.assertEqual(status["busy_timeout"], 5000)
        self.assertEqual(status["foreign_keys"], 1)

    def test_transaction_commit_and_rollback(self):
        with models.transaction() as conn:
            conn.execute("INSERT INTO habits (name) VALUES (?)", ("CommitHabit",))
        self.assertIsNotNone(models.query_one("SELECT 1 FROM habits WHERE name='CommitHabit'"))

        with self.assertRaises(RuntimeError):
            with models.transaction() as conn:
                conn.execute("INSERT INTO habits (name) VALUES (?)", ("RollbackHabit",))
                raise RuntimeError("boom")
        self.assertIsNone(models.query_one("SELECT 1 FROM habits WHERE name='RollbackHabit'"))

    def test_wal_checkpoint_and_backup_api(self):
        goals_service.create_goal("Бэкап цель", "A")
        cp = models.wal_checkpoint("PASSIVE")
        self.assertIn("busy", cp)
        self.assertEqual(cp["busy"], 0)

        backup_path = os.path.join(self.tmp.name, "backup.db")
        created = data_service.create_db_backup(backup_path)
        self.assertEqual(created, os.path.abspath(backup_path))
        self.assertTrue(os.path.isfile(backup_path))

        conn = sqlite3.connect(backup_path)
        try:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            self.assertEqual(integrity, "ok")
            row = conn.execute("SELECT goal FROM goals WHERE goal='Бэкап цель'").fetchone()
            self.assertIsNotNone(row)
        finally:
            conn.close()

    def test_resolve_db_path_priority_and_errors(self):
        explicit_db = os.path.join(self.tmp.name, "explicit.db")
        open(explicit_db, "wb").close()
        env_db = os.path.join(self.tmp.name, "env.db")
        open(env_db, "wb").close()

        # Взаимоисключение --db и --app-db
        with self.assertRaises(models.DatabasePathError):
            models.resolve_db_path(db_path=explicit_db, app_db=True)

        # --db имеет высший приоритет
        self.assertEqual(
            models.resolve_db_path(db_path=explicit_db, env={"SUPER_DISCIPLINA_DB": env_db}),
            os.path.abspath(explicit_db),
        )

        # --app-db читает SDProjectPath из Info.plist
        app_proj = os.path.join(self.tmp.name, "app_proj")
        os.makedirs(app_proj)
        app_data = os.path.join(app_proj, "data.db")
        open(app_data, "wb").close()
        plist_file = os.path.join(self.tmp.name, "Info.plist")
        with open(plist_file, "wb") as fh:
            plistlib.dump({"SDProjectPath": app_proj}, fh)

        self.assertEqual(
            models.resolve_db_path(app_db=True, plist_paths=[plist_file]),
            os.path.abspath(app_data),
        )

        # SUPER_DISCIPLINA_DB
        self.assertEqual(
            models.resolve_db_path(env={"SUPER_DISCIPLINA_DB": env_db}),
            os.path.abspath(env_db),
        )

        # Несуществующий явный путь не создаёт пустой файл
        missing = os.path.join(self.tmp.name, "does_not_exist.db")
        with self.assertRaises(models.DatabasePathError):
            models.resolve_db_path(db_path=missing)
        self.assertFalse(os.path.exists(missing))

        # Путь-директория отклоняется
        with self.assertRaises(models.DatabasePathError):
            models.resolve_db_path(db_path=self.tmp.name)

    def test_multiprocess_read_write_and_busy_handling(self):
        ctx = multiprocessing.get_context("spawn")
        procs = [
            ctx.Process(target=_mp_worker_write, args=(models.DB_PATH, i, 5))
            for i in range(3)
        ]
        for p in procs:
            p.start()
        for p in procs:
            p.join(timeout=15)
            self.assertEqual(p.exitcode, 0)

        rows = models.query("SELECT COUNT(*) AS c FROM habits")
        self.assertEqual(rows[0]["c"], 15)

        # Проверка обработки SQLITE_BUSY при удержании write-lock другим процессом
        old_timeout = models.BUSY_TIMEOUT_MS
        models.BUSY_TIMEOUT_MS = 100
        ready_q = ctx.Queue()
        release_evt = ctx.Event()
        holder = ctx.Process(
            target=_mp_worker_hold_lock, args=(models.DB_PATH, ready_q, release_evt)
        )
        holder.start()
        try:
            self.assertTrue(ready_q.get(timeout=5))
            with self.assertRaises(models.DatabaseBusyError):
                with models.transaction() as conn:
                    conn.execute("INSERT INTO habits (name) VALUES (?)", ("ShouldFail",))
        finally:
            release_evt.set()
            holder.join(timeout=5)
            models.BUSY_TIMEOUT_MS = old_timeout


class DomainServicesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db = models.DB_PATH
        models.DB_PATH = os.path.join(self.tmp.name, "domain.db")
        models.init_db()

    def tearDown(self):
        models.DB_PATH = self.old_db
        self.tmp.cleanup()

    def test_goals_limit_two_active_a(self):
        g1 = goals_service.create_goal("Цель 1", "A")
        g2 = goals_service.create_goal("Цель 2", "A")
        with self.assertRaises(ConflictError):
            goals_service.create_goal("Цель 3", "A")
        # Пауза одной из A позволяет активировать третью
        goals_service.toggle_goal(g1)
        g3 = goals_service.create_goal("Цель 3", "A")
        self.assertTrue(g3 > g2)
        with self.assertRaises(ConflictError):
            goals_service.toggle_goal(g1)
        goals_service.update_goal(g1, rank="B")
        self.assertEqual(goals_service.toggle_goal(g1), 1)
        goals_service.delete_goal(g3)

    def test_habits_and_marks_validation(self):
        hid = habits_service.create_habit("Бег")
        habits_service.set_habit_mark(hid, models.today_str(), 1)
        with self.assertRaises(ValidationError):
            habits_service.set_habit_mark(hid, models.today_str(), 0, "")
        habits_service.set_habit_mark(hid, models.today_str(), 0, "Нет сил")
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        with self.assertRaises(ValidationError):
            habits_service.set_habit_mark(hid, tomorrow, 1)
        with self.assertRaises(NotFoundError):
            habits_service.set_habit_mark(99999, models.today_str(), 1)

    def test_calendar_blocks_crud(self):
        bid = calendar_service.create_block(0, "09:00", 60, "Работа", "A", "Дом")
        state = calendar_service.get_calendar_state()
        self.assertEqual(len(state["blocks"]), 1)
        calendar_service.update_block(bid, 1, "10:30", 90, "Код", "A", "Офис")
        with self.assertRaises(ValidationError):
            calendar_service.create_block(9, "09:00", 60, "Ошибка")
        calendar_service.delete_block(bid)
        self.assertEqual(len(calendar_service.get_calendar_state()["blocks"]), 0)

    def test_anki_service_flow(self):
        deck_id = anki_service.create_deck("Linux", new_per_day=10)
        res = anki_service.create_card("ls?", "list files", deck_id=deck_id)
        review = anki_service.review_card(res["card_id"], rating=3)
        self.assertEqual(review["rating"], 3)
        anki_service.reset_card(res["card_id"])
        anki_service.delete_card(res["card_id"])
        anki_service.delete_deck(deck_id)

    def test_planning_analysis_data_settings(self):
        hid = habits_service.create_habit("Чтение")
        pid = planning_service.create_if_then_plan("Устал", "Читаю 2 страницы", hid)
        planning_service.delete_if_then_plan(pid)

        sid = planning_service.create_ritual_step("IT", "Открыть терминал", "physical")
        planning_service.delete_ritual_step(sid)

        planning_service.set_implementation_phase("1")
        planning_service.set_implementation_task("p0_1", True)
        impl = planning_service.get_implementation_state()
        self.assertEqual(impl["current_phase"], "1")
        self.assertEqual(impl["progress"]["p0_1"], 1)

        analysis_service.save_marker(models.today_str(), "7.5", "58", "4")
        analysis_service.save_energy_audit(models.today_str(), morning="4", day="5")
        analysis_service.save_weekly_review(models.today_str(), "Сдвинуть слот")
        skip_id = analysis_service.add_skip_protocol("Нет сил", models.today_str(), hid)
        analysis_service.update_skip_protocol(skip_id, True, True, "Лечь раньше")
        analysis_service.submit_report(1, models.today_str(), "Тренер")
        analysis_service.save_protection({"weekly_load_ceiling": "15ч"}, obs_flags=[True, False, False, False, False])

        dash = dashboard_service.get_dashboard_state()
        self.assertEqual(dash["obs_count"], 1)
        self.assertEqual(dash["phase"]["phase"], "1")

        # Excel roundtrip через файлы
        xlsx_path = os.path.join(self.tmp.name, "export.xlsx")
        tpl_path = os.path.join(self.tmp.name, "template.xlsx")
        data_service.export_excel_file(xlsx_path)
        data_service.template_excel_file(tpl_path)
        self.assertTrue(os.path.isfile(xlsx_path))
        self.assertTrue(os.path.isfile(tpl_path))

        settings_service.save_settings("light", "08:00", "22:00", "Друг")
        self.assertEqual(settings_service.get_settings()["theme"], "light")
        self.assertEqual(settings_service.toggle_theme(), "dark")


if __name__ == "__main__":
    unittest.main()
