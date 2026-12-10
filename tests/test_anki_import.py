# -*- coding: utf-8 -*-
"""Тесты чтения настоящих колод Anki (.apkg, .colpkg, .anki2).

Фикстуры собираются так же, как это делает сам Anki: ZIP с базой
SQLite схемы 11 внутри, поля заметок через 0x1f, колоды и типы заметок
в JSON-колонках таблицы ``col``.
"""

import io
import json
import os
import sqlite3
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta

from fckall.core import anki
from fckall.core import anki_import

MOMENT = datetime(2026, 3, 2, 9, 0, 0)
CRT = 1740787200  # 2025-03-01 00:00:00 UTC
DECK_BASIC = 1
DECK_LANG = 1700000000123
MODEL_BASIC = 1500000000000
MODEL_CLOZE = 1500000000001

SCHEMA = """
CREATE TABLE col (
    id INTEGER PRIMARY KEY, crt INTEGER, mod INTEGER, scm INTEGER, ver INTEGER,
    dty INTEGER, usn INTEGER, ls INTEGER, conf TEXT, models TEXT, decks TEXT,
    dconf TEXT, tags TEXT
);
CREATE TABLE notes (
    id INTEGER PRIMARY KEY, guid TEXT, mid INTEGER, mod INTEGER, usn INTEGER,
    tags TEXT, flds TEXT, sfld INTEGER, csum INTEGER, flags INTEGER, data TEXT
);
CREATE TABLE cards (
    id INTEGER PRIMARY KEY, nid INTEGER, did INTEGER, ord INTEGER, mod INTEGER,
    usn INTEGER, type INTEGER, queue INTEGER, due INTEGER, ivl INTEGER,
    factor INTEGER, reps INTEGER, lapses INTEGER, left INTEGER, odue INTEGER,
    odid INTEGER, flags INTEGER, data TEXT
);
"""

DECKS = {
    "1": {"id": 1, "name": "Default"},
    str(DECK_LANG): {"id": DECK_LANG, "name": "Японский::Кана"},
}
MODELS = {
    str(MODEL_BASIC): {"id": MODEL_BASIC, "name": "Basic",
                       "flds": [{"name": "Лицо", "ord": 0}, {"name": "Оборот", "ord": 1}]},
    str(MODEL_CLOZE): {"id": MODEL_CLOZE, "name": "Cloze",
                       "flds": [{"name": "Текст", "ord": 0}]},
}


def note(nid, mid, fields, tags=""):
    return (nid, f"guid{nid}", mid, 0, 0, tags, "\x1f".join(fields), 0, 0, 0, "")


def card(cid, nid, deck=1, order=0, card_type=0, queue=0, due=0, ivl=0,
         factor=2500, reps=0, lapses=0):
    return (cid, nid, deck, order, 0, 0, card_type, queue, due, ivl, factor,
            reps, lapses, 0, 0, 0, 0, "")


def collection(notes=(), cards=(), decks=None, models=None):
    """Готовый файл базы коллекции в памяти."""
    buffer = io.BytesIO()
    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "collection.db")
        connection = sqlite3.connect(path)
        connection.executescript(SCHEMA)
        connection.execute(
            "INSERT INTO col(id, crt, mod, scm, ver, dty, usn, ls, conf, models, decks, dconf, tags) "
            "VALUES (1, ?, 0, 0, 11, 0, 0, 0, '{}', ?, ?, '{}', '{}')",
            (CRT, json.dumps(models if models is not None else MODELS),
             json.dumps(decks if decks is not None else DECKS)),
        )
        connection.executemany(
            "INSERT INTO notes(id, guid, mid, mod, usn, tags, flds, sfld, csum, flags, data) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)", notes)
        connection.executemany(
            "INSERT INTO cards(id, nid, did, ord, mod, usn, type, queue, due, ivl, factor, "
            "reps, lapses, left, odue, odid, flags, data) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            cards)
        connection.commit()
        connection.close()
        with open(path, "rb") as handle:
            buffer.write(handle.read())
    return buffer.getvalue()


def package(blob=None, name="collection.anki2", extra=None):
    """ZIP-архив, как настоящий .apkg."""
    blob = blob if blob is not None else collection()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(name, blob)
        for extra_name, extra_data in (extra or {}).items():
            archive.writestr(extra_name, extra_data)
    return buffer.getvalue()


def basic_deck():
    """Одна колода: две карточки Basic, одна обратная, одна cloze."""
    notes = [
        note(1, MODEL_BASIC, ["<b>Дом</b>", "house"]),
        note(2, MODEL_BASIC, ["Кошка", "cat", "кошка, домашнее животное"], tags=" животные "),
        note(3, MODEL_CLOZE, ["Токио — {{c1::столица}} Японии"]),
    ]
    cards = [
        card(11, 1, deck=DECK_LANG, due=1000, card_type=2, queue=2, ivl=10, reps=4),
        card(12, 1, deck=DECK_LANG, order=1, due=1000, card_type=2, queue=2, ivl=10, reps=4),
        card(13, 2, deck=DECK_LANG, due=0, card_type=0, queue=0),
        card(14, 3, deck=DECK_LANG, due=0, card_type=0, queue=0),
    ]
    return collection(notes, cards)


class FormatTests(unittest.TestCase):
    """Какие файлы принимаются и какие ошибки возвращаются."""

    def test_apkg_is_read(self):
        self.assertEqual(len(anki_import.read(package(basic_deck()), "deck.apkg", MOMENT)), 1)

    def test_colpkg_is_read(self):
        decks = anki_import.read(package(basic_deck()), "all.colpkg", MOMENT)
        self.assertEqual(decks[0]["name"], "Японский::Кана")

    def test_bare_anki2_file_is_read(self):
        decks = anki_import.read(basic_deck(), "collection.anki2", MOMENT)
        self.assertEqual(sum(deck["notes"] for deck in decks), 4)

    def test_anki21_collection_inside_archive(self):
        decks = anki_import.read(package(basic_deck(), "collection.anki21"),
                                 "deck.apkg", MOMENT)
        self.assertEqual(decks[0]["name"], "Японский::Кана")

    def test_foreign_extension_is_rejected(self):
        with self.assertRaises(anki_import.AnkiImportError):
            anki_import.read(b"whatever", "deck.csv", MOMENT)

    def test_empty_file_is_rejected(self):
        with self.assertRaises(anki_import.AnkiImportError):
            anki_import.read(b"", "deck.apkg", MOMENT)

    def test_garbage_is_rejected(self):
        for blob in (b"not a deck at all", b"PK\x03\x04broken"):
            with self.subTest(blob=blob[:6]):
                with self.assertRaises(anki_import.AnkiImportError):
                    anki_import.read(blob, "deck.apkg", MOMENT)

    def test_archive_without_collection_is_rejected(self):
        with self.assertRaises(anki_import.AnkiImportError):
            anki_import.read(package(extra={"1": b"image"}), "deck.apkg", MOMENT)

    def test_empty_collection_is_rejected(self):
        with self.assertRaises(anki_import.AnkiImportError):
            anki_import.read(package(collection()), "deck.apkg", MOMENT)


class ContentTests(unittest.TestCase):
    """Что именно переносится из колоды."""

    def setUp(self):
        self.decks = anki_import.read(package(basic_deck()), "deck.apkg", MOMENT)
        self.cards = {card["question"]: card for card in self.decks[0]["cards"]}

    def test_deck_name_and_size(self):
        self.assertEqual(len(self.decks), 1)
        self.assertEqual(self.decks[0]["name"], "Японский::Кана")
        self.assertEqual(self.decks[0]["notes"], 4)

    def test_html_is_stripped_from_fields(self):
        self.assertIn("Дом", self.cards)
        self.assertEqual(self.cards["Дом"]["answer"], "Оборот: house")

    def test_reversed_card_swaps_sides(self):
        self.assertIn("house", self.cards)
        self.assertEqual(self.cards["house"]["answer"], "Лицо: Дом")

    def test_extra_fields_are_joined_with_their_names(self):
        self.assertIn("Кошка", self.cards)
        answer = self.cards["Кошка"]["answer"]
        self.assertIn("Оборот: cat", answer)
        self.assertIn("кошка, домашнее животное", answer)

    def test_cloze_note_becomes_question_and_answer(self):
        question = next(q for q in self.cards if "Токио" in q)
        self.assertIn("[…]", question)
        self.assertIn("столица", self.cards[question]["answer"])

    def test_tags_are_kept(self):
        self.assertEqual(self.cards["Кошка"]["tags"].strip(), "животные")

    def test_review_state_is_preserved(self):
        card = self.cards["Дом"]
        self.assertEqual(card["state"], anki.REVIEW)
        self.assertEqual(card["interval_days"], 10)
        self.assertEqual(card["ease_factor"], 2.5)
        self.assertEqual(card["repetitions"], 4)

    def test_review_due_is_counted_from_collection_creation(self):
        card = self.cards["Дом"]
        created = datetime.fromtimestamp(CRT).date() + timedelta(days=1000)
        self.assertEqual(card["due_date"], created.isoformat())

    def test_new_card_is_due_immediately(self):
        question = next(q for q in self.cards if "Токио" in q)
        self.assertEqual(self.cards[question]["state"], anki.NEW)
        self.assertTrue(anki.is_due(self.cards[question], MOMENT))


class SchedulingTests(unittest.TestCase):
    """Состояние импортированной карточки продолжает жить по правилам Anki."""

    def read_one(self, cards, notes=None):
        blob = collection(notes or [note(1, MODEL_BASIC, ["Вопрос", "Ответ"])], cards)
        return anki_import.read(blob, "collection.anki2", MOMENT)[0]["cards"][0]

    def test_relearning_card_is_read_as_relearning(self):
        record = self.read_one([card(11, 1, card_type=3, queue=1, due=CRT + 600, ivl=1)])
        self.assertEqual(record["state"], anki.RELEARNING)

    def test_learning_card_due_is_a_timestamp(self):
        record = self.read_one([card(11, 1, card_type=1, queue=1, due=CRT + 600)])
        self.assertEqual(record["state"], anki.LEARNING)
        self.assertEqual(record["due_at"], anki.stamp(datetime.fromtimestamp(CRT + 600)))

    def test_suspended_card_is_marked(self):
        record = self.read_one([card(11, 1, card_type=2, queue=-1, due=1000, ivl=5)])
        self.assertEqual(record["suspended"], 1)
        self.assertFalse(anki.is_due(record, MOMENT))

    def test_low_factor_is_lifted_to_minimum_ease(self):
        record = self.read_one([card(11, 1, card_type=2, queue=2, due=1, ivl=3, factor=1000)])
        self.assertEqual(record["ease_factor"], anki.DEFAULT_SETTINGS["minimum_ease"])

    def test_missing_factor_falls_back_to_starting_ease(self):
        record = self.read_one([card(11, 1, card_type=2, queue=2, due=1, ivl=3, factor=0)])
        self.assertEqual(record["ease_factor"], anki.DEFAULT_SETTINGS["starting_ease"])

    def test_imported_card_can_be_answered(self):
        record = self.read_one([card(11, 1, card_type=2, queue=2, due=1000, ivl=10, reps=3)])
        result = anki.answer(record, anki.GOOD, moment=MOMENT)
        self.assertEqual(result["state"], anki.REVIEW)
        self.assertEqual(result["interval_days"], 25)


class TextTests(unittest.TestCase):
    """Очистка текста полей."""

    def test_media_is_replaced_with_placeholders(self):
        self.assertEqual(anki_import.to_text("Слово [sound:cat.mp3]"), "Слово [звук]")
        self.assertEqual(anki_import.to_text('Слово <img src="cat.png">'),
                         "Слово [изображение]")

    def test_block_tags_become_line_breaks(self):
        self.assertEqual(anki_import.to_text("Первая<br>Вторая"), "Первая\nВторая")

    def test_entities_are_unescaped(self):
        self.assertEqual(anki_import.to_text("a &amp; b &lt;c&gt;"), "a & b <c>")

    def test_blank_lines_are_collapsed(self):
        self.assertEqual(anki_import.to_text("a<div><br></div><div><br></div>b"), "a\nb")

    def test_allowed_extensions_are_documented(self):
        self.assertEqual(set(anki_import.ALLOWED_EXTENSIONS),
                         {".apkg", ".colpkg", ".anki2", ".anki21"})


if __name__ == "__main__":
    unittest.main()
