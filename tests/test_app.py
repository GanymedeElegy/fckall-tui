import io
import re
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import openpyxl

from fckall.core import models
from tests import testing
from fckall.web.app import app


class AppTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(directory.cleanup)
        database = patch.object(models, 'DB_PATH', str(Path(directory.name) / 'test.db'))
        database.start()
        self.addCleanup(database.stop)
        models.init_db()
        self.client = testing.client()

    def test_paused_goal_can_change_rank_but_cannot_become_third_active_a(self):
        for name in ('Язык', 'Спорт'):
            self.client.post('/goals/add', data={'goal': name, 'rank': 'A'})
        paused = models.execute('INSERT INTO goals(goal, rank, active) VALUES (?, ?, 0)', ('Чтение', 'B'))
        self.client.post(f'/goals/{paused}/edit', data={'goal': 'Чтение', 'rank': 'A'})
        goal = models.query_one('SELECT rank, active FROM goals WHERE id=?', (paused,))
        self.assertEqual(tuple(goal), ('A', 0))
        self.client.post(f'/goals/{paused}/toggle')
        active = models.query_one('SELECT active FROM goals WHERE id=?', (paused,))
        self.assertEqual(active['active'], 0)

    def test_invalid_goal_is_not_added(self):
        response = self.client.post('/goals/add', data={'goal': '  ', 'rank': 'D'}, follow_redirects=True)
        self.assertIn('alert-danger', response.get_data(as_text=True))
        self.assertFalse(models.query('SELECT * FROM goals'))

    def test_tracker_reopens_existing_mark(self):
        habit = models.execute('INSERT INTO habits(name) VALUES (?)', ("L'étude",))
        response = self.client.post('/tracker/mark', json={
            'habit_id': habit, 'date': models.today_str(), 'mark': 0,
            'reason': 'Не было времени: «урок»',
        })
        self.assertEqual(response.status_code, 200)
        page = self.client.get('/tracker').get_data(as_text=True)
        self.assertIn('data-reason="Не было времени: «урок»"', page)
        self.assertNotIn('onclick="openMarkModal', page)
        response = self.client.post('/tracker/mark', json={
            'habit_id': 1000, 'date': models.today_str(), 'mark': 1,
        })
        self.assertEqual(response.status_code, 400)

    def test_weekly_review_with_a_return_and_older_misses(self):
        habit = models.execute("INSERT INTO habits(name) VALUES ('Привычка')")
        monday = date.fromisoformat(models.week_start()) - timedelta(days=7)
        for offset, mark in [(-5, 0), (-4, 0), (-3, 0), (-2, 1), (0, 0), (1, 1)]:
            day = (monday + timedelta(days=offset)).isoformat()
            models.execute('INSERT INTO habit_marks(date, habit_id, mark, done_at) VALUES (?, ?, ?, ?)',
                           (day, habit, mark, day + (' 12:00:00' if mark else ' 16:00:00')))
        response = self.client.get('/weekly-review', query_string={'week': monday.isoformat()})
        self.assertEqual(response.status_code, 200)
        self.assertIn('20 ч', response.get_data(as_text=True))
        self.assertIn('class="value">1</div>', response.get_data(as_text=True))

    def test_weekly_review_shows_recovery_change_and_goal_completion(self):
        monday = date.fromisoformat(models.week_start()) - timedelta(days=7)
        first, last = monday.isoformat(), (monday + timedelta(days=1)).isoformat()
        goal = models.execute('INSERT INTO goals(goal) VALUES (?)', ('Выучить испанский',))
        habit = models.execute('INSERT INTO habits(name, goal_id) VALUES (?, ?)', ('Повторение', goal))
        models.execute('INSERT INTO habit_marks(date, habit_id, mark) VALUES (?, ?, 1)', (first, habit))
        models.execute('INSERT INTO recovery_markers(date, sleep_hours) VALUES (?, ?)', (first, 6.5))
        models.execute('INSERT INTO recovery_markers(date, sleep_hours, wellbeing) VALUES (?, ?, 4)', (last, 8))
        page = self.client.get('/weekly-review', query_string={'week': first}).get_data(as_text=True)
        self.assertIn('Выучить испанский', page)
        self.assertIn('+1,5 ч', page)
        self.assertIn('Один замер', page)

    def test_excel_bad_row_rolls_back_everything(self):
        wb = openpyxl.load_workbook(io.BytesIO(self.client.get('/template.xlsx').data))
        wb['Цели'].append(['Новая цель'])
        wb['Маркеры'].append(['2025-12-01', 'не число', 60, 3])
        response = self.upload(wb)
        self.assertEqual(response.status_code, 200)
        self.assertIn('Маркеры', response.get_data(as_text=True))
        self.assertFalse(models.query('SELECT * FROM goals'))

    def test_excel_accepts_native_excel_dates(self):
        wb = openpyxl.load_workbook(io.BytesIO(self.client.get('/template.xlsx').data))
        wb['Трекер'].append([datetime(2025, 12, 1), 'Чтение', '✔'])
        self.assertEqual(self.upload(wb).status_code, 200)
        marks = models.query('SELECT date FROM habit_marks')
        self.assertEqual([m['date'] for m in marks], ['2025-12-01'])

    def test_all_pages_and_offline_assets(self):
        for rule in app.url_map.iter_rules():
            if 'GET' in rule.methods and not rule.arguments:
                with self.subTest(path=rule.rule):
                    self.assertEqual(self.client.get(rule.rule).status_code, 200)
        for path in ('css/style.css', 'js/app.js', 'vendor/bootstrap.bundle.min.js', 'vendor/bootstrap.min.css'):
            with self.client.get('/static/' + path) as response:
                self.assertEqual(response.status_code, 200)

    def test_dashboard_keeps_setup_steps_until_goal_block_and_habit_exist(self):
        self.assertIn('Настройте первый день', self.client.get('/').get_data(as_text=True))
        self.client.post('/goals/add', data={'goal': 'Учебный проект', 'rank': 'A'})
        self.assertIn('Настройте первый день', self.client.get('/').get_data(as_text=True))
        # Блок на другой день тоже завершает настройку расписания.
        self.client.post('/calendar/add', data={'weekday': (date.today().weekday() + 1) % 7,
                                               'time': '09:00', 'duration': '30', 'title': 'Проект'})
        self.client.post('/tracker/habit/add', data={'name': 'Разобрать задачу'})
        self.assertNotIn('Настройте первый день', self.client.get('/').get_data(as_text=True))

    def test_dashboard_separates_daily_marks_from_selected_week(self):
        habit = models.execute("INSERT INTO habits(name) VALUES ('Учёба')")
        other = models.execute("INSERT INTO habits(name) VALUES ('Прогулка')")
        models.execute("INSERT INTO habits(name) VALUES ('Чтение')")
        today = models.today_str()
        for habit_id, mark in ((habit, 1), (other, 0)):
            models.execute('INSERT INTO habit_marks(date, habit_id, mark) VALUES (?, ?, ?)',
                           (today, habit_id, mark))
        monday = date.fromisoformat(models.week_start()) - timedelta(days=7)
        for offset, mark in enumerate((1, 0, 1, 1)):
            day = (monday + timedelta(days=offset)).isoformat()
            models.execute('INSERT INTO habit_marks(date, habit_id, mark) VALUES (?, ?, ?)',
                           (day, habit, mark))
        page = self.client.get('/', query_string={'week': monday.isoformat()}).get_data(as_text=True)
        self.assertIn('<dt>Выполнено</dt><dd class="tone-good">1</dd>', page)
        self.assertIn('<dt>Пропущено</dt><dd>1</dd>', page)
        self.assertIn('<dt>Нет отметки</dt><dd>1</dd>', page)
        self.assertIn('75%', page)
        self.assertIn('3 ✔ из 4 отметок', page)

    def test_guide_is_linked_and_focus_timer_has_been_removed(self):
        home = self.client.get('/').get_data(as_text=True)
        self.assertIn('/guide#quick-start', home)
        self.assertNotIn('/blocker', home)
        self.assertEqual(self.client.get('/blocker').status_code, 404)
        guide = self.client.get('/guide').get_data(as_text=True)
        self.assertIn('id="google"', guide)
        self.assertIn('раз в 30 минут', guide)
        self.assertIn('id="cards"', guide)

    def test_every_guide_contents_link_points_to_an_existing_section(self):
        guide = self.client.get('/guide').get_data(as_text=True)
        contents = re.search(r'<nav class="card guide-nav".*?</nav>', guide, re.S).group(0)
        anchors = re.findall(r'href="#([\w-]+)"', contents)
        self.assertTrue(anchors)
        for anchor in anchors:
            with self.subTest(anchor=anchor):
                self.assertIn(f'id="{anchor}"', guide)

    def test_guide_describes_scheduler_and_deck_import(self):
        guide = self.client.get('/guide').get_data(as_text=True)
        self.assertIn('планировщике Anki', guide)
        self.assertIn('.apkg', guide)
        # Методичка не обещает обязательных 24 часов на возврат после пропуска.
        self.assertIn('фиксированного срока в 24 часа нет', guide)

    def test_recovery_signals_survive_a_partial_new_entry(self):
        today = date.today()
        for offset in range(1, 6):
            models.execute('INSERT INTO recovery_markers(date, sleep_hours, resting_pulse) VALUES (?, ?, ?)',
                           ((today - timedelta(days=offset)).isoformat(), 5, 67 if offset <= 2 else 60))
        models.execute('INSERT INTO recovery_markers(date, wellbeing) VALUES (?, 3)', (today.isoformat(),))
        self.assertEqual(len(models.check_stop_signals()), 2)
        models.execute('UPDATE recovery_markers SET sleep_hours=8 WHERE date=?', (today.isoformat(),))
        signals = models.check_stop_signals()
        self.assertEqual(len(signals), 1)
        self.assertIn('Пульс', signals[0])

    def test_invalid_calendar_and_energy_are_not_saved(self):
        pairs = [('/calendar/add', {'weekday': '8', 'title': 'Блок'}, 'calendar_blocks'),
                 ('/energy/add', {'morning': '3', 'day': '8'}, 'energy_audit')]
        for path, form, table in pairs:
            with self.subTest(path=path):
                response = self.client.post(path, data=form, follow_redirects=True)
                self.assertEqual(response.status_code, 200)
                self.assertIn('alert-danger', response.get_data(as_text=True))
                self.assertFalse(models.query('SELECT * FROM ' + table))

    def test_energy_audit_only_analyses_first_seven_days(self):
        start = date.today() - timedelta(days=8)
        # Старые версии принимали любое значение даты. Такая запись не должна ломать аудит.
        models.execute("INSERT INTO energy_audit(date, period, energy) VALUES ('', 'day', 5)")
        for offset, energy in ((0, 2), (6, 4), (7, 5)):
            models.execute('INSERT INTO energy_audit(date, period, energy) VALUES (?, ?, ?)',
                           ((start + timedelta(days=offset)).isoformat(), 'morning', energy))
        page = self.client.get('/energy').get_data(as_text=True)
        self.assertIn('Замеров за первые 7 дней: 2 из 21', page)
        self.assertIn('<td>3.0</td>', page)
        self.assertIn('<td>5</td>', page)  # Поздний замер остаётся в истории.

    def test_stop_signal_requires_consecutive_recent_nights(self):
        today = date.today()
        def save(offset, hours):
            models.execute('INSERT OR REPLACE INTO recovery_markers(date, sleep_hours) VALUES (?, ?)',
                           ((today - timedelta(days=offset)).isoformat(), hours))
        for offset in (0, 1, 3):
            save(offset, 5)
        self.assertEqual(models.check_stop_signals(), [])
        save(2, 5)
        self.assertTrue(models.check_stop_signals())
        save(0, 8)
        self.assertEqual(models.check_stop_signals(), [])

    def test_pending_skip_reminds_about_next_slot(self):
        now = datetime.now().replace(hour=8, minute=0, second=0, microsecond=0)
        goal = models.execute('INSERT INTO goals(goal, minimum) VALUES (?, ?)',
                              ('Язык', 'Пять карточек'))
        habit = models.execute('INSERT INTO habits(name, goal_id) VALUES (?, ?)', ('Карточки', goal))
        models.execute('INSERT INTO calendar_blocks(weekday, time, title, goal_id) VALUES (?, ?, ?, ?)',
                       (now.weekday(), '09:30', 'Утренний язык', goal))
        skip = models.execute('INSERT INTO skip_protocol(habit_id, date, created_at) VALUES (?, ?, ?)',
                              (habit, now.date().isoformat(), now.isoformat(sep=' ')))
        for path in ('/', '/skip-protocol'):
            page = self.client.get(path).get_data(as_text=True)
            self.assertIn('Пять карточек', page)
            self.assertIn('09:30', page)
        self.client.post(f'/skip-protocol/{skip}/update', data={'minimum_done': 'on'})
        self.assertNotIn('Пять карточек', self.client.get('/').get_data(as_text=True))

    def test_export_keeps_repetition_history_and_text(self):
        models.execute('INSERT INTO cards(question, answer, repetitions) VALUES (?, ?, ?)',
                       ('=2+2', 'Ответ', 3))
        workbook = openpyxl.load_workbook(io.BytesIO(self.client.get('/export.xlsx').data))
        self.assertEqual(workbook['Карточки']['A2'].value, '=2+2')
        self.assertEqual(workbook['Карточки']['A2'].data_type, 's')
        headers, row = list(workbook['cards'].values)
        self.assertEqual(dict(zip(headers, row))['repetitions'], 3)

    def test_deleting_goal_and_habit_cleans_linked_references(self):
        goal_id = models.execute('INSERT INTO goals(goal, rank) VALUES (?, ?)', ('Проект', 'A'))
        habit_id = models.execute('INSERT INTO habits(name, goal_id) VALUES (?, ?)', ('Код', goal_id))
        block_id = models.execute(
            'INSERT INTO calendar_blocks(weekday, time, duration, title, goal_id) VALUES (?, ?, ?, ?, ?)',
            (0, '09:00', 60, 'Утренний код', goal_id),
        )
        plan_id = models.execute(
            'INSERT INTO if_then_plans(condition, action, habit_id) VALUES (?, ?, ?)',
            ('Устал', 'Минимум 5 мин', habit_id),
        )
        skip_id = models.execute(
            'INSERT INTO skip_protocol(habit_id, date, reason) VALUES (?, ?, ?)',
            (habit_id, date.today().isoformat(), 'Нет сил'),
        )
        self.client.post(f'/goals/{goal_id}/delete')
        self.assertIsNone(models.query_one('SELECT goal_id FROM habits WHERE id = ?', (habit_id,))['goal_id'])
        self.assertIsNone(models.query_one('SELECT goal_id FROM calendar_blocks WHERE id = ?', (block_id,))['goal_id'])

        self.client.post(f'/tracker/habit/{habit_id}/delete')
        self.assertIsNone(models.query_one('SELECT habit_id FROM if_then_plans WHERE id = ?', (plan_id,))['habit_id'])
        self.assertIsNone(models.query_one('SELECT habit_id FROM skip_protocol WHERE id = ?', (skip_id,))['habit_id'])

    def test_habit_pause_toggle_and_skip_protocol_syncs_miss_mark(self):
        habit_id = models.execute('INSERT INTO habits(name) VALUES (?)', ('Чтение',))
        today = date.today().isoformat()
        self.client.post('/skip-protocol/add', data={
            'habit_id': str(habit_id), 'date': today, 'reason': 'Нет сил',
        })
        mark = models.query_one('SELECT mark, reason FROM habit_marks WHERE habit_id = ? AND date = ?',
                                (habit_id, today))
        self.assertIsNotNone(mark)
        self.assertEqual(mark['mark'], 0)
        self.assertEqual(mark['reason'], 'Нет сил')

        self.client.post(f'/tracker/habit/{habit_id}/toggle')
        self.assertEqual(models.query_one('SELECT active FROM habits WHERE id = ?', (habit_id,))['active'], 0)
        self.client.post(f'/tracker/habit/{habit_id}/toggle')
        self.assertEqual(models.query_one('SELECT active FROM habits WHERE id = ?', (habit_id,))['active'], 1)

    def test_anki_reviews_per_day_limit_caps_review_queue_and_dashboard_summary(self):
        deck_id = models.execute('INSERT INTO decks(name, new_per_day, reviews_per_day) VALUES (?, ?, ?)',
                                 ('Лимит обзоров', 0, 1))
        past = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d %H:%M:%S')
        c1 = models.execute(
            'INSERT INTO cards(deck_id, question, answer, state, due_at, interval_days) VALUES (?, ?, ?, 2, ?, 5)',
            (deck_id, 'Q1', 'A1', past),
        )
        models.execute(
            'INSERT INTO cards(deck_id, question, answer, state, due_at, interval_days) VALUES (?, ?, ?, 2, ?, 5)',
            (deck_id, 'Q2', 'A2', past),
        )
        self.assertEqual(len(models.due_cards(deck_id)), 1)
        self.assertEqual(models.anki_today_summary()['ready'], 1)
        self.client.post(f'/anki/{c1}/review', data={'rating': '3'})
        self.assertEqual(len(models.due_cards(deck_id)), 0)
        self.assertEqual(models.anki_today_summary()['ready'], 0)
        self.assertEqual(models.anki_today_summary()['answered_today'], 1)

    def test_report_rejects_future_date_and_theme_toggles_cleanly(self):
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        self.client.post('/report/submit', data={'date': tomorrow, 'mark': '1', 'recipient': 'Я'})
        self.assertFalse(models.query('SELECT * FROM reports WHERE date = ?', (tomorrow,)))

        self.assertEqual(models.get_setting('theme'), 'dark')
        self.client.post('/settings/theme', data={'next': '/'})
        self.assertEqual(models.get_setting('theme'), 'light')
        self.client.post('/settings/theme', data={'next': '/'})
        self.assertEqual(models.get_setting('theme'), 'dark')

    def test_dashboard_metrics_7_30_90_and_weekly_planned_load(self):
        today = date.today()
        habit_id = models.execute('INSERT INTO habits(name) VALUES (?)', ('Практика',))
        models.execute('INSERT INTO calendar_blocks(weekday, time, duration, title, priority) VALUES (?, ?, ?, ?, ?)',
                       (0, '09:00', 90, 'Блок A', 'A'))
        models.execute('INSERT INTO calendar_blocks(weekday, time, duration, title, priority) VALUES (?, ?, ?, ?, ?)',
                       (2, '11:00', 30, 'Блок B', 'B'))
        models.execute('INSERT INTO habit_marks(date, habit_id, mark) VALUES (?, ?, 1)', (today.isoformat(), habit_id))
        models.execute('INSERT INTO habit_marks(date, habit_id, mark) VALUES (?, ?, 0)',
                       ((today - timedelta(days=15)).isoformat(), habit_id))
        models.execute('INSERT INTO habit_marks(date, habit_id, mark) VALUES (?, ?, 1)',
                       ((today - timedelta(days=45)).isoformat(), habit_id))

        self.assertEqual(models.period_metrics(7)['percent'], 100.0)
        self.assertEqual(models.period_metrics(30)['percent'], 50.0)
        self.assertEqual(models.period_metrics(90)['percent'], 66.7)
        load = models.weekly_planned_load()
        self.assertEqual(load['total_hours'], 2.0)
        self.assertEqual(load['by_priority_hours']['A'], 1.5)
        self.assertEqual(load['by_priority_hours']['B'], 0.5)
        page = self.client.get('/').get_data(as_text=True)
        self.assertIn('Динамика за 7 / 30 / 90 дней', page)
        self.assertIn('2.0 ч', page)

    def upload(self, wb):
        content = io.BytesIO()
        wb.save(content)
        content.seek(0)
        return self.client.post('/import', data={'file': (content, 'test.xlsx')}, follow_redirects=True)


class FormTokenTests(unittest.TestCase):
    """Токен сессии: без него изменяющие запросы не выполняются."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(directory.cleanup)
        database = patch.object(models, 'DB_PATH', str(Path(directory.name) / 'token-test.db'))
        database.start()
        self.addCleanup(database.stop)
        models.init_db()
        self.client = testing.client()

    def test_post_without_token_from_alien_page_changes_nothing(self):
        stranger = app.test_client()  # чужая страница: сессии и токена у неё нет
        for path, form in [('/goals/add', {'goal': 'Цель', 'rank': 'A'}),
                           ('/tracker/habit/add', {'name': 'Привычка'}),
                           ('/calendar/add', {'weekday': '0', 'time': '09:00',
                                              'duration': '30', 'title': 'Блок'})]:
            with self.subTest(path=path):
                self.assertEqual(stranger.post(path, data=form).status_code, 403)
        self.assertFalse(models.query('SELECT * FROM goals'))
        self.assertFalse(models.query('SELECT * FROM habits'))
        self.assertFalse(models.query('SELECT * FROM calendar_blocks'))

    def test_token_of_another_session_is_rejected(self):
        other = app.test_client()
        other.get('/')
        with other.session_transaction() as session:
            stolen = session['csrf_token']
        response = app.test_client().post(
            '/goals/add', data={'goal': 'Цель', 'rank': 'A', 'csrf_token': stolen})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(models.query('SELECT * FROM goals'))

    def test_forms_and_pages_carry_the_session_token(self):
        page = self.client.get('/').get_data(as_text=True)
        with self.client.session_transaction() as session:
            token = session['csrf_token']
        self.assertTrue(token)
        self.assertIn(f'<meta name="csrf-token" content="{token}">', page)
        for path in ('/calendar', '/settings', '/tracker', '/import-export'):
            with self.subTest(path=path):
                page = self.client.get(path).get_data(as_text=True)
                forms = re.findall(r'<form[^>]*method="post"[^>]*>', page)
                self.assertTrue(forms)
                for match in re.finditer(r'<form[^>]*method="post"[^>]*>', page):
                    # Поле лежит внутри формы: иначе браузер его не отправит.
                    block = page[match.end():page.find('</form>', match.end())]
                    self.assertIn('name="csrf_token"', block, match.group(0))

    def test_token_is_accepted_from_header_for_json_requests(self):
        habit = models.execute('INSERT INTO habits(name) VALUES (?)', ('Чтение',))
        stranger = app.test_client()
        stranger.get('/')
        with stranger.session_transaction() as session:
            token = session['csrf_token']
        response = stranger.post('/tracker/mark', headers={'X-CSRF-Token': token},
                                 json={'habit_id': habit, 'date': models.today_str(), 'mark': 1})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(models.query_one('SELECT mark FROM habit_marks')['mark'], 1)


class MigrationTests(unittest.TestCase):
    """Версия схемы в файле базы и пошаговые миграции."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(directory.cleanup)
        database = patch.object(models, 'DB_PATH', str(Path(directory.name) / 'migration.db'))
        database.start()
        self.addCleanup(database.stop)

    def legacy_database(self):
        """База прежней версии: в recovery_markers ещё нет колонки wellbeing."""
        conn = models.get_db()
        conn.executescript(
            "CREATE TABLE recovery_markers ("
            " id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " date TEXT NOT NULL UNIQUE,"
            " sleep_hours REAL,"
            " resting_pulse INTEGER);"
            "INSERT INTO recovery_markers(date, sleep_hours) VALUES ('2026-01-02', 7.5);"
        )
        conn.commit()
        conn.close()

    def old_cards_table(self):
        """База версии 1: у карточек ещё нет колонок состояния планировщика."""
        conn = models.get_db()
        conn.executescript(
            "CREATE TABLE cards ("
            " id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " question TEXT NOT NULL,"
            " answer TEXT NOT NULL,"
            " ease_factor REAL DEFAULT 2.5,"
            " interval_days REAL DEFAULT 0,"
            " repetitions INTEGER DEFAULT 0,"
            " due_date TEXT DEFAULT '',"
            " last_reviewed TEXT DEFAULT '');"
            "INSERT INTO cards(question, answer, due_date, repetitions, interval_days)"
            " VALUES ('Вопрос', 'Ответ', '2026-01-05', 4, 12);"
        )
        conn.commit()
        conn.close()

    def test_working_migrations_pass_on_a_database_with_old_cards_table(self):
        """Настоящая схема и настоящие шаги на базе, где cards без state.

        Индекс по `cards(state, due_at)` нельзя создавать до миграции: на
        такой базе он падал с «no such column: state», и журнал не запускался.
        """
        self.old_cards_table()
        models.init_db()
        models.init_db()  # повторный запуск безопасен
        conn = models.get_db()
        self.assertIn('state', models.columns(conn, 'cards'))
        self.assertIn('due_at', models.columns(conn, 'cards'))
        self.assertEqual(models.schema_version(conn), models.SCHEMA_VERSION)
        conn.close()
        card = models.query_one('SELECT * FROM cards')
        # Старый срок переносится, карточка считается бывшей в обороте.
        self.assertEqual(card['due_at'], '2026-01-05 00:00:00')
        self.assertEqual(card['due_date'], '2026-01-05')
        self.assertEqual(card['state'], models.anki.REVIEW)
        self.assertEqual(card['interval_days'], 12)

    def test_fresh_database_records_schema_version(self):
        models.init_db()
        conn = models.get_db()
        self.assertEqual(models.schema_version(conn), models.SCHEMA_VERSION)
        conn.close()

    def test_migration_adds_column_to_existing_database_and_keeps_rows(self):
        self.legacy_database()
        step = lambda conn: models.ensure_column(conn, 'recovery_markers', 'wellbeing', 'INTEGER')
        with patch.object(models, 'MIGRATIONS', [(1, step)]), patch.object(models, 'SCHEMA_VERSION', 1):
            models.init_db()
            models.init_db()  # повторный запуск шаг не повторяет
        conn = models.get_db()
        self.assertIn('wellbeing', models.columns(conn, 'recovery_markers'))
        self.assertEqual(models.schema_version(conn), 1)
        self.assertEqual(models.query_one('SELECT sleep_hours FROM recovery_markers')['sleep_hours'], 7.5)
        models.execute("UPDATE recovery_markers SET wellbeing=? WHERE date='2026-01-02'", (4,))
        self.assertEqual(models.query_one('SELECT wellbeing FROM recovery_markers')['wellbeing'], 4)
        conn.close()

    def test_failed_migration_leaves_database_untouched(self):
        self.legacy_database()

        def broken(conn):
            models.ensure_column(conn, 'recovery_markers', 'wellbeing', 'INTEGER')
            raise RuntimeError('обрыв миграции')

        with patch.object(models, 'MIGRATIONS', [(1, broken)]), patch.object(models, 'SCHEMA_VERSION', 1):
            with self.assertRaises(RuntimeError):
                models.init_db()
        conn = models.get_db()
        self.assertNotIn('wellbeing', models.columns(conn, 'recovery_markers'))
        self.assertEqual(models.schema_version(conn), 0)
        self.assertEqual(models.query_one('SELECT sleep_hours FROM recovery_markers')['sleep_hours'], 7.5)
        conn.close()


class DeckApiTests(unittest.TestCase):
    """Экран карточек: загрузка колоды, ответ и настройки колоды через маршруты."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(directory.cleanup)
        database = patch.object(models, 'DB_PATH', str(Path(directory.name) / 'anki.db'))
        database.start()
        self.addCleanup(database.stop)
        models.init_db()
        self.client = testing.client()

    def upload(self, content, name='deck.apkg'):
        return self.client.post('/anki/import', data={'file': (io.BytesIO(content), name)},
                                content_type='multipart/form-data', follow_redirects=True)

    def simple_package(self, rows=2):
        """Настоящий .apkg с карточками Basic, собранный как в Anki."""
        import test_anki_import as fixtures
        notes = [fixtures.note(index, fixtures.MODEL_BASIC, [f'Вопрос {index}', f'Ответ {index}'])
                 for index in range(1, rows + 1)]
        cards = [fixtures.card(100 + index, index, deck=fixtures.DECK_LANG)
                 for index in range(1, rows + 1)]
        return fixtures.package(fixtures.collection(notes, cards))

    def test_page_is_empty_without_decks(self):
        page = self.client.get('/anki').get_data(as_text=True)
        self.assertIn('Сейчас повторять нечего', page)
        self.assertIn('Загрузить колоду Anki', page)

    def test_upload_creates_deck_and_cards(self):
        response = self.upload(self.simple_package(3))
        page = response.get_data(as_text=True)
        self.assertIn('Загружено карточек: 3', page)
        self.assertIn('Японский::Кана', page)
        self.assertEqual(models.query_one('SELECT COUNT(*) AS c FROM cards')['c'], 3)

    def test_anki_media_reimport_and_playback(self):
        import re
        import test_anki_import as f
        import zstandard
        from anki.import_export_pb2 import MediaEntries

        fields = ['[sound:cat.mp3]', '<img src="cat%20photo.png"> [sound:missing.wav]']
        blob = f.collection([f.note(1, f.MODEL_BASIC, fields)], [f.card(1, 1)])
        self.upload(f.package(blob))
        models.execute('UPDATE cards SET repetitions=9')
        files = {'0': b'sound', '1': b'image', 'media': b'{"0":"cat.mp3","1":"cat photo.png"}'}
        page = self.upload(f.package(blob, extra=files)).get_data(as_text=True)
        self.assertEqual([r['repetitions'] for r in models.query('SELECT repetitions FROM cards')], [9])
        self.assertIn('[звук]', page)
        self.assertLess(page.index('<audio'), page.index('class="study-back'))
        self.assertGreater(page.index('class="anki-image'), page.index('class="study-back'))
        audio, image = re.findall(r'src="(/anki/media/[^" ]+)"', page)
        with self.client.get(audio, headers={'Range': 'bytes=1-3'}) as response:
            self.assertEqual(response.status_code, 206)
            self.assertEqual(response.mimetype, 'audio/mpeg')
            self.assertEqual(response.data, b'oun')
        with self.client.get(image) as response:
            self.assertEqual(response.mimetype, 'image/png')
            self.assertEqual(response.data, b'image')
        self.assertEqual(self.client.get('/anki/media/cat.mp3').status_code, 404)

        manifest = MediaEntries()
        manifest.entries.add(name='cat.mp3')
        compress = zstandard.ZstdCompressor().compress
        modern = f.collection([f.note(2, f.MODEL_BASIC, fields)], [f.card(2, 2)])
        package = f.package(compress(modern), 'collection.anki21b', {
            'media': compress(manifest.SerializeToString()), '0': compress(b'other sound')})
        page = self.upload(package).get_data(as_text=True)
        self.assertEqual(page.count('<audio'), 2)
        self.assertEqual(page.count(audio), 1)

    def test_repeated_upload_does_not_double_cards(self):
        content = self.simple_package(2)
        self.upload(content)
        page = self.upload(content).get_data(as_text=True)
        self.assertIn('Пропущено повторов: 2', page)
        self.assertEqual(models.query_one('SELECT COUNT(*) AS c FROM cards')['c'], 2)

    def test_broken_file_is_reported_and_nothing_is_saved(self):
        response = self.upload(b'not a deck', 'deck.apkg')
        self.assertIn('alert-danger', response.get_data(as_text=True))
        self.assertFalse(models.query('SELECT * FROM decks'))

    def test_review_moves_card_along_learning_steps(self):
        self.upload(self.simple_package(1))
        card = models.query_one('SELECT * FROM cards')
        first = self.client.post(f'/anki/{card["id"]}/review', data={'rating': '3'}).get_json()
        self.assertTrue(first['ok'])
        self.assertEqual(first['state'], 1)  # шаг обучения, а не интервал в днях
        self.assertEqual(first['label'], '10 мин')
        second = self.client.post(f'/anki/{card["id"]}/review', data={'rating': '3'}).get_json()
        self.assertEqual(second['state'], 2)  # выпуск в обзор
        self.assertGreaterEqual(second['interval_days'], 1)
        card = models.query_one('SELECT fsrs_json FROM cards WHERE id=?', (card['id'],))
        self.assertTrue(card['fsrs_json'])
        self.assertEqual(models.query_one('SELECT COUNT(*) AS c FROM card_reviews')['c'], 2)

    def test_review_rejects_unknown_rating_and_unknown_card(self):
        self.upload(self.simple_package(1))
        card = models.query_one('SELECT * FROM cards')
        self.assertEqual(self.client.post(f'/anki/{card["id"]}/review',
                                          data={'rating': '5'}).status_code, 400)
        self.assertEqual(self.client.post('/anki/999/review', data={'rating': '3'}).status_code, 404)

    def test_old_quality_scale_is_still_accepted(self):
        self.upload(self.simple_package(1))
        card = models.query_one('SELECT * FROM cards')
        result = self.client.post(f'/anki/{card["id"]}/review', data={'quality': '5'}).get_json()
        self.assertEqual(result['rating'], 4)  # «Легко» из прежней шкалы 0–5

    def test_new_cards_stop_at_daily_limit(self):
        self.upload(self.simple_package(3))
        deck = models.query_one('SELECT * FROM decks')
        self.client.post(f'/anki/deck/{deck["id"]}/settings', data={'new_per_day': '1'})
        self.assertEqual(len(models.due_cards()), 1)
        page = self.client.get('/anki').get_data(as_text=True)
        self.assertIn('<span data-anki-position>1</span> / 1', page)
        # Счётчик колоды тоже не обещает больше, чем доступно сегодня.
        self.assertIn('1 новых', page)

    def test_deck_settings_are_validated(self):
        self.upload(self.simple_package(1))
        deck = models.query_one('SELECT * FROM decks')
        self.client.post(f'/anki/deck/{deck["id"]}/settings',
                         data={'learn_steps': '5, 30, мусор', 'graduating_interval': '0',
                               'interval_modifier': '99'})
        row = models.query_one('SELECT * FROM decks')
        self.assertEqual(row['learn_steps'], '5 30')
        self.assertEqual(row['graduating_interval'], 1)  # нижняя граница
        self.assertEqual(row['interval_modifier'], 5.0)  # верхняя граница

    def test_deleting_deck_removes_its_cards_and_reviews(self):
        self.upload(self.simple_package(2))
        card = models.query_one('SELECT * FROM cards')
        self.client.post(f'/anki/{card["id"]}/review', data={'rating': '3'})
        deck = models.query_one('SELECT * FROM decks')
        self.client.post(f'/anki/deck/{deck["id"]}/delete')
        self.assertFalse(models.query('SELECT * FROM decks'))
        self.assertFalse(models.query('SELECT * FROM cards'))
        self.assertFalse(models.query('SELECT * FROM card_reviews'))

    def test_manual_card_goes_to_the_default_deck(self):
        self.client.post('/anki/add', data={'question': '2+2', 'answer': '4'})
        card = models.query_one('SELECT * FROM cards')
        self.assertEqual(card['state'], 0)
        self.assertEqual(models.query_one('SELECT name FROM decks')['name'], models.DEFAULT_DECK)

    def test_card_needs_both_sides(self):
        response = self.client.post('/anki/add', data={'question': 'Только вопрос', 'answer': ' '},
                                    follow_redirects=True)
        self.assertIn('alert-danger', response.get_data(as_text=True))
        self.assertFalse(models.query('SELECT * FROM cards'))


if __name__ == '__main__':
    unittest.main()
