import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from fckall.core import models, sleep as calc
from fckall.services import sleep as service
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

    def test_recording_night_does_not_touch_existing_tables(self):
        models.execute("INSERT INTO recovery_markers(date, sleep_hours) VALUES (?, 7)", (models.today_str(),))
        before = {table: models.query_one(f"SELECT COUNT(*) AS n FROM {table}")["n"]
                  for table in ("recovery_markers", "habits", "goals", "cards", "reports")}
        self.fill_nights(2)
        service.save_profile("06:30", 480)
        service.save_screening(["breathing"], True)
        after = {table: models.query_one(f"SELECT COUNT(*) AS n FROM {table}")["n"] for table in before}
        self.assertEqual(before, after)

    def test_window_requires_screening_and_fourteen_nights(self):
        self.fill_nights()
        with self.assertRaises(ValidationError):
            service.start_window()
        service.save_screening([], True)
        self.assertEqual(service.start_window(), 465)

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
