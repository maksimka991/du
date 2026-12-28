import json
from contextlib import closing
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from backend import database, review, today as today_module
from backend.vocab_parser import normalize_lemma
from test_import import LibraryTestCase


class TodaySessionTests(LibraryTestCase):
    def setUp(self):
        super().setUp()
        self.client.post("/api/words/sync")
        self.now = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
        clock = patch.object(review, "utc_now", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.cards = self.client.get("/api/cards").json()["cards"]

    def _card_id(self, headword):
        return next(c["id"] for c in self.cards if c["headword"] == headword)

    def _set_review_state(self, headword, stage=0, due_at=None):
        due_at = due_at or (self.now - timedelta(hours=1))
        with closing(database.get_connection()) as conn, conn:
            conn.execute(
                """
                INSERT INTO review_state (
                    card_id, due_at, interval_minutes, recall_streak,
                    mastery_stage, last_stage_advance_day, preferred_direction
                ) VALUES (?, ?, 0, 0, ?, '', 'de_to_uk')
                ON CONFLICT(card_id) DO UPDATE SET
                    due_at = excluded.due_at,
                    mastery_stage = excluded.mastery_stage
                """,
                (self._card_id(headword), due_at.isoformat(), stage),
            )

    def _exercise_item(self, exercise_key, headword):
        exercises = self.client.get("/api/exercises/context?smart=false").json()["exercises"]
        norm = normalize_lemma(headword)
        for item in exercises[exercise_key]:
            raw = item.get("headword") or item.get("answer_headword") or item.get("word_lemma") or ""
            if normalize_lemma(raw) == norm:
                return item
        raise AssertionError(f"Немає {exercise_key} для {headword}")

    def _insert_item_progress(
        self,
        *,
        item_key,
        exercise_type,
        word_lemma,
        needs_review,
        resolution_state,
        next_due_at,
        fail_count=0,
    ):
        with closing(database.get_connection()) as conn, conn:
            conn.execute(
                """
                INSERT INTO item_progress (
                    item_key, exercise_type, module_slug, word_lemma, grammar_tag,
                    attempts, correct_count, fail_count, streak, needs_review,
                    last_seen_at, next_due_at, resolution_state
                ) VALUES (?, ?, '', ?, '', 1, ?, ?, 0, ?, ?, ?, ?)
                ON CONFLICT(item_key) DO UPDATE SET
                    attempts = 1,
                    correct_count = excluded.correct_count,
                    fail_count = excluded.fail_count,
                    needs_review = excluded.needs_review,
                    last_seen_at = excluded.last_seen_at,
                    next_due_at = excluded.next_due_at,
                    resolution_state = excluded.resolution_state
                """,
                (
                    item_key,
                    exercise_type,
                    word_lemma,
                    0 if needs_review else 1,
                    fail_count,
                    needs_review,
                    self.now.isoformat(),
                    next_due_at.isoformat(),
                    resolution_state,
                ),
            )

    def test_session_balanced_portion_limit_and_mastery_steps(self):
        self._set_review_state("der Schlüssel", stage=1)
        self._set_review_state("die Tür", stage=2)
        self._set_review_state("geben", stage=3)

        response = self.client.get("/api/today/session?limit=10")
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        total = len(self.cards)
        self.assertEqual(payload["limit"], 10)
        self.assertEqual(payload["counts"]["due_words"], total)
        self.assertEqual(payload["actionable_today_count"], total)
        self.assertEqual(len(payload["items"]), 10)
        self.assertEqual(payload["forecast"]["tomorrow"], 0)
        self.assertEqual(payload["forecast"]["this_week"], 0)
        self.assertEqual(len(payload["forecast"]["days"]), 7)

        by_word = {}
        for item in payload["items"]:
            lemma = normalize_lemma(item.get("word_lemma") or item.get("headword") or "")
            if lemma:
                by_word.setdefault(lemma, []).append(item)

        schluessel = by_word[normalize_lemma("der Schlüssel")][0]
        self.assertEqual(schluessel["kind"], "exercise")
        self.assertEqual(schluessel["exercise_key"], "cloze_grammar")
        self.assertEqual(schluessel["source"], "due_word")
        self.assertEqual(schluessel["mastery_stage"], 1)

        tuer = by_word[normalize_lemma("die Tür")][0]
        self.assertEqual(tuer["kind"], "exercise")
        self.assertEqual(tuer["exercise_key"], "order_full")
        self.assertEqual(tuer["mastery_stage"], 2)

        geben = by_word["geben"][0]
        self.assertEqual(geben["kind"], "card")
        self.assertEqual(geben["mode"], "uk_to_de")
        self.assertEqual(geben["direction"], "uk_to_de")
        self.assertEqual(geben["mastery_stage"], 3)

        new_grammar = [it for it in payload["items"] if it["source"] == "new_grammar"]
        self.assertTrue(1 <= len(new_grammar) <= 2)
        actionable_selected = len(payload["items"]) - len(new_grammar)
        self.assertEqual(payload["remaining_after_portion"], total - actionable_selected)
        self.assertGreaterEqual(payload["estimated_minutes"], 1)

        short = self.client.get("/api/today/session?limit=6").json()
        self.assertEqual(len(short["items"]), 6)
        short_new = [it for it in short["items"] if it["source"] == "new_grammar"]
        self.assertEqual(len(short_new), 1)
        self.assertEqual(short["remaining_after_portion"], total - 5)
        self.assertGreater(short["remaining_after_portion"], payload["remaining_after_portion"])

    def test_errors_hints_tail_and_forecast(self):
        helfen_item = self._exercise_item("cloze_grammar", "helfen")
        self._insert_item_progress(
            item_key=helfen_item["item_key"],
            exercise_type="cloze_grammar",
            word_lemma="helfen",
            needs_review=1,
            resolution_state="error_pending",
            next_due_at=self.now,
            fail_count=1,
        )
        grammar_detail = self.client.get("/api/grammar/modules/strong_verbs").json()
        grammar_item = grammar_detail["sub_exercises"][0]["items"][0]
        self._insert_item_progress(
            item_key=grammar_item["item_key"],
            exercise_type="grammar",
            word_lemma="",
            needs_review=0,
            resolution_state="hint_pending",
            next_due_at=self.now + timedelta(days=1),
        )

        counts = self.client.get("/api/today/counts").json()
        total = len(self.cards)
        self.assertEqual(counts["counts"]["active_errors"], 1)
        self.assertEqual(counts["counts"]["hint_pending"], 1)
        self.assertEqual(counts["counts"]["due_words"], total)
        # helfen є і активною помилкою, і due-карткою — рахуємо слово один раз (+1 hint_pending grammar)
        self.assertEqual(counts["actionable_today_count"], total + 1)
        self.assertIn("forecast", counts)

        payload = self.client.get("/api/today/session?limit=6").json()
        self.assertEqual(payload["actionable_today_count"], total + 1)
        first = payload["items"][0]
        self.assertEqual(first["source"], "error")
        self.assertEqual(first["exercise_key"], "cloze_grammar")
        self.assertEqual(normalize_lemma(first["word_lemma"]), "helfen")
        second = payload["items"][1]
        self.assertEqual(second["source"], "hint_pending")
        self.assertEqual(second["kind"], "grammar")
        self.assertEqual(second["item_key"], grammar_item["item_key"])
        helfen_items = [
            it
            for it in payload["items"]
            if normalize_lemma(it.get("word_lemma") or it.get("headword") or "") == "helfen"
        ]
        self.assertEqual(len(helfen_items), 1, "Слово з активною помилкою не дублюється в сесії")
        self.assertEqual(len(payload["items"]), 6)

        # Прогноз із БД: завтра 1 картка, через 2 дні 1 картка, hint_pending не входить
        self._set_review_state("warten", stage=0, due_at=self.now + timedelta(days=1))
        self._set_review_state("die Tür", stage=0, due_at=self.now + timedelta(days=2))
        forecast = self.client.get("/api/today/counts").json()["forecast"]
        self.assertEqual(forecast["tomorrow"], 1)
        self.assertEqual(forecast["in_2_days"], 1)
        self.assertEqual(forecast["this_week"], 2)
        offsets = {day["offset"]: day for day in forecast["days"]}
        self.assertEqual(offsets[1]["label"], "завтра")
        self.assertEqual(offsets[1]["count"], 1)
        self.assertEqual(offsets[2]["label"], "через 2 дні")
        self.assertEqual(offsets[2]["count"], 1)

    def test_due_word_count_uses_same_lemma_dedup_as_session(self):
        headword = "der Schlüssel"
        duplicate_pack = {
            "pack_title": "Дублікат для перевірки лічильника",
            "category": "Інша категорія",
            "cards": [{
                "headword": headword,
                "translation": "ключ",
                "sentences": [{
                    "level": "просте",
                    "de": "Der Schlüssel ist hier.",
                    "uk": "Ключ тут.",
                }],
            }],
        }
        response = self.send(json.dumps(duplicate_pack))
        self.assertEqual(response.status_code, 200, response.text)

        counts = self.client.get("/api/today/counts").json()["counts"]
        unique_due_lemmas = {
            normalize_lemma(card["headword"])
            for card in self.client.get("/api/cards").json()["cards"]
        }
        self.assertEqual(counts["due_words"], len(unique_due_lemmas))

        session = self.client.get("/api/today/session?limit=30").json()
        selected = [
            normalize_lemma(item.get("headword") or item.get("word_lemma") or "")
            for item in session["items"]
            if item.get("source") == "due_word"
        ]
        self.assertEqual(len(selected), len(set(selected)))

    def test_limit_15_and_allow_early_tail_rating(self):
        payload = self.client.get("/api/today/session?limit=15").json()
        self.assertEqual(payload["limit"], 15)
        self.assertLessEqual(len(payload["items"]), 15)

        card_id = self._card_id("der Schlüssel")
        first = self.client.post(
            f"/api/review/{card_id}",
            json={"rating": "again", "direction": "de_to_uk"},
        )
        self.assertEqual(first.status_code, 200, first.text)
        blocked = self.client.post(
            f"/api/review/{card_id}",
            json={"rating": "good", "direction": "de_to_uk"},
        )
        self.assertEqual(blocked.status_code, 409)
        early = self.client.post(
            f"/api/review/{card_id}",
            json={"rating": "good", "direction": "de_to_uk", "allow_early": True},
        )
        self.assertEqual(early.status_code, 200, early.text)
        self.assertEqual(early.json()["mastery_stage"], 1)

    def test_mastery_stage_fallback_when_preferred_exercises_missing(self):
        hw = "der Schlüssel"
        card_id = self._card_id(hw)
        q = {
            "card_id": card_id,
            "headword": hw,
            "translation": "ключ",
            "mastery_stage": 1,
            "next_intervals": {},
        }
        # stage 1: cloze_grammar відсутній, але є cloze_audio (група 2)
        cloze_audio = self._exercise_item("cloze_audio", hw)
        wb_index = {cloze_audio["item_key"]: ("cloze_audio", cloze_audio)}
        item = today_module._build_due_word_item(q, wb_index, {}, self.now.isoformat())
        self.assertEqual(item["kind"], "exercise")
        self.assertEqual(item["exercise_key"], "cloze_audio")
        self.assertEqual(item["mastery_stage"], 1)
        self.assertIn("Крок 1 → 2", item["label"])

        # stage 2: order_full відсутній, але є інша вправа групи 3+
        fallback2 = None
        fallback2_key = ""
        for ex_key in ("order_clause", "vanishing", "context_remix", "skeleton"):
            try:
                fallback2 = self._exercise_item(ex_key, hw)
                fallback2_key = ex_key
                break
            except AssertionError:
                continue
        self.assertIsNotNone(fallback2, "Для слова має бути хоч одна вправа групи 3+")
        q2 = {**q, "mastery_stage": 2}
        wb2 = {fallback2["item_key"]: (fallback2_key, fallback2)}
        item2 = today_module._build_due_word_item(q2, wb2, {}, self.now.isoformat())
        self.assertEqual(item2["kind"], "exercise")
        self.assertEqual(item2["exercise_key"], fallback2_key)
        self.assertIn("Крок 2 → 3", item2["label"])

        # Якщо вправ немає взагалі — активна картка UA → DE, яка справді піднімає stage
        item3 = today_module._build_due_word_item(q, {}, {}, self.now.isoformat())
        self.assertEqual(item3["kind"], "card")
        self.assertEqual(item3["mode"], "uk_to_de")
        self.assertEqual(item3["direction"], "uk_to_de")
        self.assertIn("Крок 1 → 2", item3["label"])
        self._set_review_state(hw, stage=1)
        res = self.client.post(
            f"/api/review/{card_id}",
            json={"rating": "good", "direction": "uk_to_de"},
        )
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["mastery_stage"], 2)
