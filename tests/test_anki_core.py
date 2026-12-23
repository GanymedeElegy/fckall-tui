# -*- coding: utf-8 -*-
"""Интеграция с официальным ядром Anki: карточка, очередь, ответ, сброс."""

import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from fckall.core import anki, anki_core, models
from fckall.services import anki as anki_service


class AnkiCoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(directory.cleanup)
        database = patch.object(models, 'DB_PATH', str(Path(directory.name) / 'core.db'))
        database.start()
        self.addCleanup(database.stop)
        models.init_db()
        self.deck_id = models.ensure_deck('Японский')

    def card(self, card_id):
        return dict(models.query_one('SELECT * FROM cards WHERE id = ?', (card_id,)))

    def test_new_card_previews_come_from_official_scheduler(self):
        card_id = models.add_card('Q', 'A', self.deck_id)
        labels = models.card_previews(self.card(card_id))
        self.assertEqual(labels[anki.AGAIN], '1 мин')
        self.assertEqual(labels[anki.HARD], '6 мин')
        self.assertEqual(labels[anki.GOOD], '10 мин')
        self.assertTrue(models.query_one(
            'SELECT anki_card_id FROM cards WHERE id = ?', (card_id,))['anki_card_id'])

    def test_grade_uses_official_collection_and_mirrors_state(self):
        card_id = models.add_card('Q', 'A', self.deck_id)
        first = models.grade_card(card_id, anki.GOOD)
        self.assertEqual(first['state'], anki.LEARNING)
        self.assertEqual(first['repetitions'], 1)
        second = models.grade_card(card_id, anki.GOOD)
        self.assertEqual(second['state'], anki.REVIEW)
        self.assertGreaterEqual(second['interval_days'], 1)
        self.assertIn('"engine": "anki"', second['fsrs_json'])
        col = anki_core.collection(models.DB_PATH)
        anki_card = col.get_card(second['anki_card_id'])
        self.assertEqual(anki_card.type, anki.REVIEW)
        self.assertEqual(anki_card.reps, 2)

    def test_existing_sql_state_is_carried_into_sidecar(self):
        due = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d %H:%M:%S')
        card_id = models.execute(
            'INSERT INTO cards(deck_id, question, answer, state, due_at, due_date, '
            'interval_days, ease_factor, repetitions) VALUES (?, ?, ?, 2, ?, ?, 10, 2.5, 4)',
            (self.deck_id, 'Q', 'A', due, due[:10]),
        )
        col = anki_core.collection(models.DB_PATH)
        card = anki_core.ensure_card(col, self.card(card_id),
                                     dict(models.query_one('SELECT * FROM decks WHERE id = ?', (self.deck_id,))),
                                     db_path=models.DB_PATH)
        self.assertEqual(card.type, anki.REVIEW)
        self.assertEqual(card.ivl, 10)
        self.assertEqual(card.reps, 4)

    def test_deck_settings_reach_official_config(self):
        card_id = models.add_card('Q', 'A', self.deck_id)
        models.execute("UPDATE decks SET learn_steps = '5 30' WHERE id = ?", (self.deck_id,))
        labels = models.card_previews(self.card(card_id))
        self.assertEqual(labels[anki.GOOD], '30 мин')

    def test_reset_and_delete_touch_official_collection(self):
        card_id = models.add_card('Q', 'A', self.deck_id)
        models.grade_card(card_id, anki.GOOD)
        row = self.card(card_id)
        col = anki_core.collection(models.DB_PATH)
        anki_cid = row['anki_card_id']
        anki_service.reset_card(card_id)
        reset = col.get_card(anki_cid)
        self.assertEqual(reset.type, anki.NEW)
        self.assertEqual(reset.reps, 0)
        anki_service.delete_card(card_id)
        with self.assertRaises(Exception):
            col.get_card(anki_cid)

    def test_separate_decks_use_separate_anki_decks(self):
        other = models.ensure_deck('История')
        first = models.add_card('Q1', 'A1', self.deck_id)
        second = models.add_card('Q2', 'A2', other)
        models.card_previews(self.card(first))
        models.card_previews(self.card(second))
        col = anki_core.collection(models.DB_PATH)
        names = {col.decks.get(col.get_card(self.card(cid)['anki_card_id']).did)['name']
                 for cid in (first, second)}
        self.assertEqual(names, {'Японский', 'История'})


if __name__ == '__main__':
    unittest.main()
