# -*- coding: utf-8 -*-
"""Тесты планировщика Anki: шаги обучения, выпуск, обзор, забывание."""

import unittest
from datetime import datetime, timedelta

from fckall.core import anki

MONDAY = datetime(2026, 3, 2, 9, 0, 0)


def fresh(moment=MONDAY):
    return anki.fresh_card(moment)


def after(card, rating, moment=MONDAY, **overrides):
    """Ответ по карточке: возвращает полное состояние для следующего шага."""
    conf = anki.settings(**overrides) if overrides else None
    return {**card, **anki.answer(card, rating, conf, moment)}


class LearningStepsTests(unittest.TestCase):
    """Новая карточка идёт по шагам обучения в минутах."""

    def test_good_walks_through_steps_and_graduates(self):
        card = fresh()
        first = anki.answer(card, anki.GOOD, moment=MONDAY)
        self.assertEqual(first["state"], anki.LEARNING)
        self.assertEqual(first["step"], 1)
        self.assertEqual(first["due_at"], "2026-03-02 09:10:00")

        second = anki.answer({**card, **first}, anki.GOOD, moment=MONDAY)
        self.assertEqual(second["state"], anki.REVIEW)
        self.assertEqual(second["interval_days"], 1)
        # Обзор начинается с календарного дня, а не через 24 часа.
        self.assertEqual(second["due_at"], "2026-03-03 00:00:00")

    def test_easy_graduates_immediately_with_easy_interval(self):
        result = anki.answer(fresh(), anki.EASY, moment=MONDAY)
        self.assertEqual(result["state"], anki.REVIEW)
        self.assertEqual(result["interval_days"], 4)

    def test_again_restarts_learning_from_the_first_step(self):
        card = after(fresh(), anki.GOOD)
        self.assertEqual(card["step"], 1)
        result = anki.answer(card, anki.AGAIN, moment=MONDAY)
        self.assertEqual(result["step"], 0)
        self.assertEqual(result["state"], anki.LEARNING)
        self.assertEqual(result["due_at"], "2026-03-02 09:01:00")

    def test_hard_stays_on_step_and_uses_midpoint_delay(self):
        result = anki.answer(fresh(), anki.HARD, moment=MONDAY)
        self.assertEqual(result["state"], anki.LEARNING)
        # Между 1 и 10 минутами — середина, как в Anki.
        self.assertEqual(result["due_at"], "2026-03-02 09:06:00")

    def test_learning_step_delay_is_counted_in_minutes(self):
        card = after(fresh(), anki.GOOD, moment=MONDAY)
        later = MONDAY + timedelta(minutes=10)
        self.assertTrue(anki.is_due(card, later))
        self.assertFalse(anki.is_due(card, MONDAY))


class ReviewTests(unittest.TestCase):
    """Повторение карточек в обзоре: интервал, ease, забывание."""

    def review_card(self, interval=10, ease=2.5):
        card = anki.fresh_card(MONDAY - timedelta(days=20))
        card.update({
            "state": anki.REVIEW, "interval_days": interval,
            "ease_factor": ease, "repetitions": 5, "due_at": "2026-03-02 00:00:00",
        })
        return card

    def test_good_multiplies_interval_by_ease(self):
        result = anki.answer(self.review_card(10, 2.5), anki.GOOD, moment=MONDAY)
        self.assertEqual(result["interval_days"], 25)
        self.assertEqual(result["ease_factor"], 2.5)

    def test_hard_uses_1_2_factor_and_lowers_ease(self):
        result = anki.answer(self.review_card(10, 2.5), anki.HARD, moment=MONDAY)
        self.assertEqual(result["interval_days"], 12)  # 10 × 1,2
        self.assertEqual(result["ease_factor"], 2.35)

    def test_easy_adds_bonus_and_raises_ease(self):
        result = anki.answer(self.review_card(10, 2.5), anki.EASY, moment=MONDAY)
        # 10 × (2,5 + 0,15) × 1,3 = 34,45 → 34 дня.
        self.assertEqual(result["interval_days"], 34)
        self.assertEqual(result["ease_factor"], 2.65)

    def test_again_sends_card_to_relearning_and_counts_lapse(self):
        result = anki.answer(self.review_card(10, 2.5), anki.AGAIN, moment=MONDAY)
        self.assertEqual(result["state"], anki.RELEARNING)
        self.assertEqual(result["lapses"], 1)
        self.assertEqual(result["ease_factor"], 2.3)
        self.assertEqual(result["due_at"], "2026-03-02 09:10:00")

    def test_ease_never_falls_below_minimum(self):
        card = self.review_card(10, 1.3)
        result = anki.answer(card, anki.AGAIN, moment=MONDAY)
        self.assertEqual(result["ease_factor"], 1.3)

    def test_interval_always_grows_for_review(self):
        for rating in (anki.HARD, anki.GOOD, anki.EASY):
            with self.subTest(rating=rating):
                card = self.review_card(1, 1.3)
                result = anki.answer(card, rating, moment=MONDAY)
                self.assertGreater(result["interval_days"], 1)

    def test_maximum_interval_caps_the_result(self):
        card = self.review_card(1000, 2.5)
        conf = anki.settings(maximum_interval=500)
        self.assertEqual(anki.answer(card, anki.EASY, conf, MONDAY)["interval_days"], 500)


class RelearningTests(unittest.TestCase):
    """После забывания карточка возвращается в обзор сокращённым интервалом."""

    def test_relearning_graduation_keeps_shortened_interval(self):
        card = anki.fresh_card(MONDAY - timedelta(days=30))
        card.update({
            "state": anki.REVIEW, "interval_days": 20, "ease_factor": 2.5,
            "repetitions": 6, "due_at": "2026-03-02 00:00:00",
        })
        lapsed = {**card, **anki.answer(card, anki.AGAIN, moment=MONDAY)}
        self.assertEqual(lapsed["state"], anki.RELEARNING)
        self.assertEqual(lapsed["interval_days"], 1)
        graduated = anki.answer(lapsed, anki.GOOD, moment=MONDAY)
        self.assertEqual(graduated["state"], anki.REVIEW)
        self.assertEqual(graduated["interval_days"], 1)


class PreviewTests(unittest.TestCase):
    """Подписи к кнопкам показывают, что станет с интервалом."""

    def test_new_card_previews_match_anki_defaults(self):
        labels = anki.preview(fresh(), moment=MONDAY)
        self.assertEqual(labels[anki.AGAIN], "1 мин")
        self.assertEqual(labels[anki.HARD], "6 мин")
        self.assertEqual(labels[anki.GOOD], "10 мин")
        self.assertEqual(labels[anki.EASY], "4 дн.")

    def test_review_card_previews_grow_left_to_right(self):
        card = anki.fresh_card(MONDAY)
        card.update({"state": anki.REVIEW, "interval_days": 10, "ease_factor": 2.5,
                     "repetitions": 3})
        labels = anki.preview(card, moment=MONDAY)
        self.assertEqual(labels[anki.GOOD], "25 дн.")
        self.assertEqual(labels[anki.EASY], "1 мес.")

    def test_format_days_switches_units(self):
        self.assertEqual(anki.format_days(1), "1 дн.")
        self.assertEqual(anki.format_days(29), "29 дн.")
        self.assertEqual(anki.format_days(60), "2 мес.")
        self.assertEqual(anki.format_days(730), "2 г.")


class DeckSettingsTests(unittest.TestCase):
    """Настройки колоды меняют поведение планировщика."""

    def test_custom_steps_are_used(self):
        result = anki.answer(fresh(), anki.GOOD, anki.settings(learn_steps=[5]),
                             MONDAY)
        self.assertEqual(result["state"], anki.REVIEW)
        self.assertEqual(result["interval_days"], 1)

    def test_interval_modifier_shortens_review_but_never_below_one_day(self):
        card = anki.fresh_card(MONDAY)
        card.update({"state": anki.REVIEW, "interval_days": 10, "ease_factor": 2.0})
        conf = anki.settings(interval_modifier=0.5)
        # 10 × 2,0 × 0,5 = 10, но Anki гарантирует рост хотя бы на день.
        self.assertEqual(anki.answer(card, anki.GOOD, conf, MONDAY)["interval_days"], 11)

    def test_unknown_rating_is_rejected(self):
        for rating in (0, 5, -1, None):
            with self.subTest(rating=rating):
                with self.assertRaises(ValueError):
                    anki.answer(fresh(), rating)


class QueueTests(unittest.TestCase):
    """Порядок показа: обучение, затем обзор, в конце новые."""

    def test_queue_puts_learning_first_and_new_last(self):
        new = {"id": 3, "state": anki.NEW, "due_at": "2026-03-02 00:00:00"}
        review = {"id": 2, "state": anki.REVIEW, "due_at": "2026-03-02 00:00:00"}
        learning = {"id": 1, "state": anki.LEARNING, "due_at": "2026-03-02 09:05:00"}
        order = sorted([new, review, learning], key=lambda card: anki.queue_key(card, MONDAY))
        self.assertEqual([card["id"] for card in order], [1, 2, 3])

    def test_suspended_card_is_never_due(self):
        card = {"state": anki.NEW, "due_at": "2026-03-01 00:00:00", "suspended": 1}
        self.assertFalse(anki.is_due(card, MONDAY))

    def test_old_card_without_due_at_is_treated_as_new(self):
        card = {"question": "Вопрос", "ease_factor": 2.5, "interval_days": 0}
        self.assertTrue(anki.is_due(card, MONDAY))
        self.assertEqual(anki.state_of(card), anki.NEW)

    def test_due_at_wins_over_legacy_due_date(self):
        card = {"state": anki.REVIEW, "due_at": "2026-03-05 00:00:00",
                "due_date": "2026-03-01"}
        self.assertFalse(anki.is_due(card, MONDAY))


if __name__ == "__main__":
    unittest.main()
