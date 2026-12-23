import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from fckall.core import models, sleep as calc
from fckall.services import analysis, sleep as service
from fckall.services.errors import ValidationError
from tests import testing


class SleepCalculationTests(unittest.TestCase):
    def test_night_crossing_midnight_and_efficiency(self):
        result = calc.night(date(2026, 1, 2), "23:00", "07:00", 30, 30)
        self.assertEqual(result["in_bed_min"], 480)
        self.assertEqual(result["asleep_min"], 420)
        self.assertEqual(result["efficiency"], 88)

    def test_bed_after_midnight_belongs_to_same_wake_date(self):
        result = calc.night(date(2026, 1, 2), "00:30", "09:00", 15, 0)
        self.assertEqual(result["in_bed_min"], 510)

    def test_invalid_night_is_rejected(self):
        with self.assertRaises(ValueError):
            calc.night(date(2026, 1, 2), "23:00", "07:00", 500, 0)
        with self.assertRaises(ValueError):
            calc.night(date(2026, 1, 2), "10:00", "11:00", 0, 0)

    def test_window_never_below_six_hours(self):
        rows = [{"wake_date": f"2026-01-{i + 1:02d}", "bed_time": "01:00",
                 "wake_time": "07:00", "sleep_latency_min": 60, "night_wake_min": 60}
                for i in range(14)]
        self.assertEqual(calc.initial_window(rows), 360)

    def test_window_review_uses_efficiency_and_stops_for_sleepiness(self):
        def rows(efficiency):
            latency = 480 - round(480 * efficiency / 100)
            return [{"wake_date": f"2026-02-{i + 1:02d}", "bed_time": "23:00",
                     "wake_time": "07:00", "sleep_latency_min": latency,
                     "night_wake_min": 0, "sleepiness": 3} for i in range(7)]
        self.assertEqual(calc.review_window(rows(95), 420)[0], 435)
        self.assertEqual(calc.review_window(rows(75), 420)[0], 405)
        self.assertEqual(calc.review_window(rows(75), 360)[0], 360)
        sleepy = rows(75)
        for row in sleepy:
            row["sleepiness"] = 5
        self.assertEqual(calc.review_window(sleepy, 420)[0], 450)


class SleepServiceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(directory.cleanup)
        database = patch.object(models, "DB_PATH", str(Path(directory.name) / "test.db"))
        database.start()
        self.addCleanup(database.stop)
        models.init_db()
        self.client = testing.client()
        self.today = date.fromisoformat(models.today_str())

    def fill_nights(self, count=14, latency=30):
        for i in range(count):
            day = self.today - timedelta(days=i)
            service.save_entry(day, "23:00", "07:00", latency, 15, 3)

    def test_recording_night_only_updates_markers(self):
        models.execute("INSERT INTO recovery_markers(date, sleep_hours) VALUES (?, 7)", (models.today_str(),))
        before = {table: models.query_one(f"SELECT COUNT(*) AS n FROM {table}")["n"]
                  for table in ("habits", "goals", "cards", "reports")}
        self.fill_nights(2)
        service.save_profile("06:30", 480)
        service.save_screening(["breathing"], True)
        after = {table: models.query_one(f"SELECT COUNT(*) AS n FROM {table}")["n"] for table in before}
        self.assertEqual(before, after)
        self.assertEqual(len(analysis.get_markers()['markers']), 2)
        analysis.save_marker(str(self.today), 9, 55, 4)
        self.assertEqual(analysis.get_markers()['markers'][0]['sleep_hours'], 7.2)
        service.save_entry(self.today, '23:00', '07:00', 0, 0)
        self.assertEqual(analysis.get_markers()['markers'][0]['sleep_hours'], 8)
        service.delete_entry(service.entries()[0]['id'])
        marker = analysis.get_markers()['markers'][0]
        self.assertEqual((marker['sleep_hours'], marker['resting_pulse'], marker['wellbeing']), (7, 55, 4))

    def test_window_requires_screening_and_fourteen_nights(self):
        self.fill_nights()
        with self.assertRaises(ValidationError):
            service.start_window()
        service.save_screening([], True)
        with self.assertRaises(ValidationError):
            service.start_window()
        self.fill_nights(latency=75)
        self.assertEqual(service.start_window(), 420)
        service.save_entry(self.today, '23:00', '07:00', 60, 0, 5)
        self.assertEqual(service.get_state()['profile']['window_mode'], 'stabilize')

    def test_two_consecutive_safe_nights_per_step(self):
        service.save_screening([], True)
        service.start_shift('08:00', 'standard')
        models.execute('UPDATE sleep_profile SET shift_started_at=?', (str(self.today-timedelta(days=5)),))
        for offset in (4, 2):
            service.save_entry(self.today-timedelta(days=offset), '23:30', '07:30', 10, 0, 2)
        self.assertEqual(service.get_state()['plan']['hits'], 1)
        service.save_entry(self.today-timedelta(days=1), '23:30', '07:30', 10, 0, 2)
        self.assertEqual(service.get_state()['plan']['wake'], '07:00')
        service.save_entry(self.today, '01:30', '07:00', 10, 0, 4)
        self.assertTrue(service.get_state()['rhythm']['recovery'])
        self.assertEqual(service.get_state()['plan']['hits'], 0)
        self.assertIn('Шаг 2 из 2', self.client.get('/sleep').get_data(as_text=True))

    def test_midnight_checkin_and_return(self):
        now = datetime.combine(self.today, datetime.min.time()) + timedelta(minutes=15)
        service.evening_checkin([], now)
        self.assertEqual(service.daily_context(now=now)['morning_bed'], '00:15')
        service.save_entry(self.today-timedelta(days=1), '00:15', '07:00', 15, 0)
        service.save_entry(self.today, '23:00', '07:00', 15, 0)
        self.assertEqual(service.week(self.today)['returns'], 1)

    def test_integrated_pages_and_stop_signals(self):
        for i in range(7):
            day = str(self.today-timedelta(days=i))
            late = i < 3
            service.save_entry(day, '04:00' if late else '23:00', '09:00' if late else '07:00',
                               10, 0, 4 if late else 2, late_reason='Работа' if late else '')
            analysis.save_energy_audit(day, 2 if late else 4)
        self.assertEqual(len(models.check_stop_signals()), 3)
        self.assertIn('4.0/5', service.compare(self.today)['messages'][0])
        for path in ['/', '/sleep', '/weekly-review', '/energy', '/skip-protocol', '/protection', '/markers', '/calendar']:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
        for _ in range(2):
            self.client.post('/sleep/if-then', data={'reason': 'Работа'})
        self.assertEqual(len(models.query('SELECT * FROM if_then_plans')), 1)

    def test_regular_missing_and_consecutive(self):
        self.fill_nights(3)
        self.assertEqual(service.week(self.today)['sri'], 100)
        service.delete_entry(service.entries()[1]['id'])
        self.assertIsNone(service.week(self.today)['sri'])

    def test_backfill_and_restore_manual_marker(self):
        import sqlite3
        with sqlite3.connect(':memory:') as conn:
            conn.row_factory = sqlite3.Row
            conn.executescript(models.SCHEMA)
            conn.execute("INSERT INTO sleep_diary(wake_date,bed_time,wake_time,sleep_latency_min,night_wake_min) "
                         "VALUES ('2026-01-01','23:00','07:00',30,0)")
            conn.execute("INSERT INTO recovery_markers(date,sleep_hours) VALUES ('2026-01-01',8)")
            models.migration_sleep_plan(conn)
            models.migration_sleep_plan(conn)
            self.assertEqual(conn.execute('SELECT previous_hours FROM sleep_diary').fetchone()[0], 8)
            self.assertEqual(conn.execute('SELECT sleep_hours FROM recovery_markers').fetchone()[0], 7.5)

    def test_protection_and_shift_safety(self):
        service.save_profile('07:00', 570)
        self.assertEqual(models.get_setting('sleep_max'), '9.5')
        analysis.save_protection({'sleep_min': 7, 'sleep_max': 9})
        self.assertEqual(service.get_state()['profile']['target_sleep_minutes'], 540)
        service.save_screening([], True)
        with self.assertRaises(ValidationError):
            service.start_shift('09:00', 'fast')
        service.save_entry(self.today, '00:00', '09:00', 10, 0, 2)
        service.start_shift('09:00', 'fast')
        self.assertEqual(service.get_state()['plan']['wake'], '08:15')

    def test_red_flag_blocks_window(self):
        self.fill_nights()
        service.save_screening(["drowsy_driving"], True)
        with self.assertRaises(ValidationError):
            service.start_window()

    def test_page_contains_core_actions_and_current_schedule(self):
        self.fill_nights(1)
        page = self.client.get("/sleep").get_data(as_text=True)
        self.assertIn("Записать ночь", page)
        self.assertIn("Подъём", page)
        self.assertIn("Скрининг", page)

    def test_invalid_entry_shows_error_and_is_not_saved(self):
        response = self.client.post("/sleep/diary", data={
            "wake_date": models.today_str(), "bed_time": "23:00", "wake_time": "07:00",
            "sleep_latency_min": "500", "night_wake_min": "0",
        }, follow_redirects=True)
        self.assertIn("Ночь не сохранена", response.get_data(as_text=True))
        self.assertEqual(models.query("SELECT * FROM sleep_diary"), [])


if __name__ == "__main__":
    unittest.main()
