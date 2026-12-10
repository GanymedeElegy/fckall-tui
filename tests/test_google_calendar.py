import io
import os
import stat
import tempfile
import unittest
from datetime import date, datetime, time, timedelta, timezone
from http.client import IncompleteRead
from pathlib import Path
from unittest.mock import patch

import openpyxl

from fckall.core import agenda
from fckall.core import google_calendar
from fckall.core import models
from tests import testing
from fckall.web.app import app

FEED_URL = 'https://calendar.google.com/calendar/ical/journal%40example.com/private-test-key/basic.ics'


def feed(*events):
    lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Discipline Test//RU']
    for event in events:
        lines.extend(['BEGIN:VEVENT', *event.splitlines(), 'END:VEVENT'])
    return ('\r\n'.join([*lines, 'END:VCALENDAR']) + '\r\n').encode('utf-8')


def timed(day, uid, title, start, end, transp='OPAQUE'):
    start_utc, end_utc = (datetime.combine(day, time.fromisoformat(clock)).astimezone(timezone.utc)
                          for clock in (start, end))
    return (f'UID:{uid}\nSUMMARY:{title}\nTRANSP:{transp}\n'
            f'DTSTART:{start_utc:%Y%m%dT%H%M%SZ}\nDTEND:{end_utc:%Y%m%dT%H%M%SZ}')


class FeedTests(unittest.TestCase):
    def test_recurring_events_use_event_timezone_and_honor_exceptions(self):
        content = feed(
            'UID:weekly\nSUMMARY:Повтор\nDTSTART;TZID=America/New_York:20260301T090000\n'
            'DTEND;TZID=America/New_York:20260301T100000\nRRULE:FREQ=WEEKLY;COUNT=5\n'
            'EXDATE;TZID=America/New_York:20260315T090000',
            'UID:weekly\nSEQUENCE:1\nSUMMARY:Перенос\n'
            'RECURRENCE-ID;TZID=America/New_York:20260322T090000\n'
            'DTSTART;TZID=America/New_York:20260322T150000\nDURATION:PT1H',
            'UID:weekly\nSEQUENCE:1\nSTATUS:CANCELLED\n'
            'RECURRENCE-ID;TZID=America/New_York:20260329T090000\n'
            'DTSTART;TZID=America/New_York:20260329T090000',
            'UID:all-day\nSUMMARY:Выходные\nDTSTART;VALUE=DATE:20260307\nDTEND;VALUE=DATE:20260309',
        )
        events = google_calendar.parse_events(content, date(2026, 2, 28), date(2026, 3, 31))
        self.assertEqual(sorted((row[0], row[1], row[2], row[4]) for row in events), [
            ('2026-03-01T14:00:00+00:00', '2026-03-01T15:00:00+00:00', 0, 'Повтор'),
            ('2026-03-07', '2026-03-09', 1, 'Выходные'),
            ('2026-03-08T13:00:00+00:00', '2026-03-08T14:00:00+00:00', 0, 'Повтор'),
            ('2026-03-22T19:00:00+00:00', '2026-03-22T20:00:00+00:00', 0, 'Перенос'),
        ])

    def test_public_ical_is_allowed_and_generic_urls_are_rejected(self):
        url = 'https://calendar.google.com/calendar/ical/en.russian%23holiday%40group.v.calendar.google.com/public/basic.ics'
        self.assertEqual(google_calendar.validated_url(' ' + url + '\n'), url)
        for value in ('', 'https://calendar.google.com/', 'https://example.com/basic.ics'):
            with self.subTest(value=value), self.assertRaises(google_calendar.CalendarError):
                google_calendar.validated_url(value)

    def test_bad_feed_and_unsupported_recurrence_report_friendly_errors(self):
        with self.assertRaisesRegex(google_calendar.CalendarError, 'не удалось прочитать'):
            google_calendar.parse_events(b'Not a calendar', date(2026, 3, 1), date(2026, 4, 1))
        content = feed('UID:frequent\nDTSTART:20260301T090000Z\nRRULE:FREQ=MINUTELY')
        with self.assertRaisesRegex(google_calendar.CalendarError, 'повторы'):
            google_calendar.parse_events(content, date(2026, 3, 1), date(2026, 4, 1))

    def test_interrupted_download_becomes_sync_error(self):
        with patch.object(google_calendar, 'build_opener') as opener:
            stream = opener.return_value.open.return_value.__enter__.return_value
            stream.read.side_effect = IncompleteRead(b'BEGIN:VCALENDAR')
            with self.assertRaisesRegex(google_calendar.CalendarError, 'Не удалось'):
                google_calendar.download_feed(FEED_URL)


class CalendarTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(folder.cleanup)
        database = patch.object(models, 'DB_PATH', str(Path(folder.name) / 'calendar-test.db'))
        database.start()
        self.addCleanup(database.stop)
        models.init_db()
        self.client = testing.client()
        self.day = date.today()
        self.client.get('/calendar')

    def post(self, action, **data):
        return self.client.post('/calendar/google/' + action, data=data, follow_redirects=True)

    def connect(self, content):
        with patch.object(google_calendar, 'download_feed', return_value=content) as download:
            response = self.post('connect', feed_url=FEED_URL)
            download.assert_called_once_with(FEED_URL)
        self.assertIn('Google Calendar подключён', response.get_data(as_text=True))
        self.assertNotIn(FEED_URL, response.get_data(as_text=True))
        return response

    def test_schedule_combines_events_with_local_blocks_without_double_counting(self):
        day, tomorrow = self.day, self.day + timedelta(days=1)
        self.connect(feed(
            timed(day, 'first', 'Встреча', '09:00', '10:00'),
            timed(day, 'second', 'Созвон', '09:30', '11:00'),
            timed(day, 'free', 'Свободное окно', '11:00', '11:30', 'TRANSPARENT'),
            f'UID:holiday\nSUMMARY:Праздник\nDTSTART;VALUE=DATE:{day:%Y%m%d}\nDTEND;VALUE=DATE:{tomorrow:%Y%m%d}',
        ))
        for clock, title in [('09:30', 'Блок IT'), ('11:00', 'Блок языка')]:
            self.client.post('/calendar/add', data={'weekday': day.weekday(), 'time': clock,
                                                   'duration': '30', 'title': title, 'priority': 'A'})
        now = datetime.combine(day, time(9, 15)).astimezone(timezone.utc)
        schedule = agenda.make_agenda(day, 1, now=now)['days'][0]
        self.assertEqual(schedule['google_count'], 4)
        self.assertEqual(schedule['busy_duration'], '2 ч')
        self.assertEqual(schedule['local_count'], 2)
        self.assertEqual(schedule['local_duration'], '1 ч')
        self.assertEqual(schedule['conflicts'], 1)
        self.assertEqual([row['title'] for row in schedule['rows'] if row['conflict']], ['Блок IT'])
        self.assertEqual(schedule['next']['title'], 'Блок IT')
        self.assertEqual([row['title'] for row in schedule['ongoing']], ['Встреча'])
        self.assertFalse(models.query('SELECT * FROM habit_marks'))
        for path in ('/', '/calendar', '/schedule/today', '/schedule/week'):
            response = self.client.get(path)
            page = response.get_data(as_text=True)
            with self.subTest(path=path):
                self.assertIn('Пересечение с Google', page)
                self.assertIn('Праздник', page)
                self.assertIn('Блок IT', page)
                self.assertNotIn(FEED_URL, page)
                self.assertIn('no-store', response.headers['Cache-Control'])

    def test_failed_replacement_preserves_current_calendar_and_shows_feedback(self):
        self.connect(feed(timed(self.day, 'current', 'Старая встреча', '09:00', '10:00')))
        replacement = FEED_URL.replace('test-key', 'new-key')
        with patch.object(google_calendar, 'download_feed', side_effect=google_calendar.CalendarError('Нет доступа')):
            response = self.post('connect', feed_url=replacement, week=models.week_start())
        self.assertEqual(response.history[0].location, '/calendar?week=' + models.week_start())
        page = response.get_data(as_text=True)
        self.assertIn('Нет доступа', page)
        self.assertIn('Старая встреча', page)
        self.assertNotIn(replacement, page)
        self.assertEqual(models.query_one('SELECT feed_url FROM google_calendar')['feed_url'], FEED_URL)

    def test_automatic_refresh_throttles_and_offline_keeps_last_snapshot(self):
        self.connect(feed(timed(self.day, 'first', 'До обновления', '09:00', '10:00')))
        old = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        with patch.object(google_calendar, 'download_feed', return_value=feed(
            timed(self.day, 'second', 'После обновления', '09:00', '10:00'),
        )) as download:
            google_calendar.refresh()
            download.assert_not_called()
            models.execute('UPDATE google_calendar SET attempted_at=?', (old,))
            google_calendar.refresh()
            download.assert_called_once_with(FEED_URL)
        with patch.object(google_calendar, 'download_feed', side_effect=google_calendar.CalendarError('Без сети')) as download:
            response = self.post('refresh')
            self.assertIn('Без сети', response.get_data(as_text=True))
            self.assertIn('После обновления', response.get_data(as_text=True))
            self.assertNotIn('До обновления', response.get_data(as_text=True))
            self.assertIn('последний снимок', self.client.get('/').get_data(as_text=True))
            download.assert_called_once_with(FEED_URL)  # Просмотр страниц не вызывает сетевых запросов.
        distant = (self.day + timedelta(days=90)).isoformat()
        self.assertIn('Часть дат вне снимка Google',
                      self.client.get('/calendar', query_string={'week': distant}).get_data(as_text=True))

    def test_disconnect_clears_cache_but_keeps_local_blocks_and_excel_is_private(self):
        self.connect(feed(timed(self.day, 'first', 'Личное событие', '09:00', '10:00')))
        if os.name == 'posix':
            self.assertEqual(stat.S_IMODE(Path(models.DB_PATH).stat().st_mode), 0o600)
        models.execute('INSERT INTO calendar_blocks(weekday, time, title) VALUES (?, ?, ?)',
                       (self.day.weekday(), '10:30', 'Локальный блок'))
        workbook = openpyxl.load_workbook(io.BytesIO(self.client.get('/export.xlsx').data))
        self.assertIn('calendar_blocks', workbook.sheetnames)
        self.assertNotIn('google_calendar', workbook.sheetnames)
        self.assertNotIn('google_events', workbook.sheetnames)
        workbook.close()
        response = self.post('disconnect')
        self.assertIn('Не подключён', response.get_data(as_text=True))
        self.assertIn('Локальный блок', response.get_data(as_text=True))
        self.assertNotIn('Личное событие', response.get_data(as_text=True))
        self.assertEqual(google_calendar.snapshot(self.day, self.day + timedelta(days=1)), (None, []))
        self.assertFalse(models.query('SELECT * FROM google_events'))

    def test_schedule_splits_events_at_local_midnight(self):
        day = self.day
        tomorrow = day + timedelta(days=1)
        start = agenda.local_time(day, time(23, 30))
        end = agenda.local_time(tomorrow, time(0, 30))
        self.connect(feed(f'UID:overnight\nSUMMARY:Ночное событие\n'
                          f'DTSTART:{start:%Y%m%dT%H%M%SZ}\nDTEND:{end:%Y%m%dT%H%M%SZ}'))
        before, after = agenda.make_agenda(day, 2)['days']
        self.assertEqual([(d['rows'][0]['label'], d['rows'][0]['until'], d['busy_duration'])
                          for d in (before, after)], [('23:30', '24:00', '30 мин'), ('00:00', '00:30', '30 мин')])

    def test_form_rejects_bad_address_and_requires_session_token(self):
        with patch.object(google_calendar, 'download_feed') as download:
            stranger = app.test_client()  # чужая страница: токена сессии у неё нет
            self.assertEqual(stranger.post('/calendar/google/connect',
                                           data={'feed_url': FEED_URL}).status_code, 403)
            self.assertIn('Вставьте адрес iCal', self.post('connect', feed_url='https://example.com/basic.ics').get_data(as_text=True))
            download.assert_not_called()
        self.assertFalse(models.query('SELECT * FROM google_calendar'))
