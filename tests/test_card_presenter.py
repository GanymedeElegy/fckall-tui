# -*- coding: utf-8 -*-
import unittest

from fckall.core import card_presenter


class CardPresenterTests(unittest.TestCase):
    def test_parses_and_orders_labelled_fields(self):
        result = card_presenter.back(
            "translation: cat; transcription: /kæt/; "
            "context: The cat sat on the mat.; article: a cat"
        )
        kinds = [field["kind"] for field in result["fields"]]
        self.assertEqual(kinds, ["translation", "transcription", "article", "context"])
        self.assertEqual(result["fields"][0]["value"], "cat")
        self.assertEqual(result["fields"][3]["value"], "The cat sat on the mat.")

    def test_russian_labels_and_newlines(self):
        result = card_presenter.back(
            "Перевод: дом\nТранскрипция: /dəʊm/\nКонтекст: Мой дом у моря"
        )
        self.assertEqual(
            [field["kind"] for field in result["fields"]],
            ["translation", "transcription", "context"],
        )

    def test_json_payload(self):
        result = card_presenter.back('{"translation": "дом", "context": "Мой дом"}')
        self.assertEqual(
            [field["kind"] for field in result["fields"]], ["translation", "context"]
        )

    def test_plain_text_stays_single_field(self):
        result = card_presenter.back("4")
        self.assertEqual(len(result["fields"]), 1)
        self.assertEqual(result["fields"][0]["value"], "4")
        self.assertEqual(result["fields"][0]["kind"], "other")

    def test_front_splits_main_and_extra(self):
        front = card_presenter.front("translation: кот; article: м. р.")
        self.assertEqual(front["main"], "кот")
        self.assertEqual([field["kind"] for field in front["extra"]], ["article"])

    def test_empty_answer(self):
        result = card_presenter.back("")
        self.assertTrue(result["empty"])
        self.assertEqual(result["fields"], [])


if __name__ == "__main__":
    unittest.main()
