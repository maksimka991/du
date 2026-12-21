import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from backend import review
from test_import import LibraryTestCase


class WorkbenchAndArchitectureTests(LibraryTestCase):
    def test_vocab_sync_and_clean_spoken_lemma(self):
        sync_res = self.client.post("/api/words/sync")
        self.assertEqual(sync_res.status_code, 200)
        words_res = self.client.get("/api/words")
        self.assertEqual(words_res.status_code, 200)
        payload = words_res.json()
        self.assertGreaterEqual(payload["total"], 350)

        zuhoeren = self.client.get("/api/words?search=zuhören").json()["words"]
        self.assertTrue(zuhoeren)
        self.assertEqual(zuhoeren[0]["spoken_lemma"], "zuhören")
        self.assertNotIn("+", zuhoeren[0]["spoken_lemma"])

        wid = zuhoeren[0]["id"]
        self.assertEqual(self.client.patch(f"/api/words/{wid}", json={"status": "learning"}).status_code, 200)
        updated = self.client.get("/api/words?search=zuhören").json()["words"][0]
        self.assertEqual(updated["status"], "learning")

    def test_review_rotates_all_three_sentence_levels(self):
        now = datetime(2026, 2, 1, 12, tzinfo=timezone.utc)
        with patch.object(review, "utc_now", side_effect=lambda: now):
            first_item = self.client.get("/api/review/queue").json()["queue"][0]
            cid = first_item["card_id"]
            seen_levels = [first_item["sentence"]["level"]]

            for _ in range(2):
                res = self.client.post(f"/api/review/{cid}", json={"rating": "again"}).json()
                now += timedelta(minutes=res["interval_minutes"] + 1)
                queue = self.client.get("/api/review/queue").json()["queue"]
                card_entry = next(item for item in queue if item["card_id"] == cid)
                seen_levels.append(card_entry["sentence"]["level"])

            self.assertEqual(seen_levels, ["просте", "середнє", "складніше"])

    def test_normalized_token_popup_resolved_from_words(self):
        self.client.post("/api/words/sync")
        compact_pack = {
            "pack_title": "Компактний тест",
            "category": "Тест нормалізації",
            "cards": [
                {
                    "headword": "der Tisch",
                    "translation": "стіл",
                    "sentences": [
                        {
                            "level": "просте",
                            "de": "Kannst du mir den Schlüssel geben?",
                            "uk": "Можеш дати мені ключ?",
                            "tokens": [
                                {"word": "geben", "lemma": "geben", "pos": "verb", "context_role": "Infinitiv"}
                            ],
                        }
                    ],
                }
            ],
        }
        res = self.send(json.dumps(compact_pack))
        self.assertEqual(res.status_code, 200, res.text)
        cards = self.client.get("/api/cards?search=der Tisch").json()["cards"]
        tok = cards[0]["sentences"][0]["tokens"][0]
        self.assertIsNotNone(tok.get("popup"))
        self.assertEqual(tok["popup"]["infinitive"], "geben")

    def test_all_13_context_exercises_and_9_grammar_modules(self):
        self.client.post("/api/words/sync")
        ex_res = self.client.get("/api/exercises/context?ladder=true")
        self.assertEqual(ex_res.status_code, 200)
        ex = ex_res.json()["exercises"]
        expected_keys = {
            "cloze_grammar", "cloze_audio", "cloze_collocation", "triple_context",
            "order_full", "order_clause", "vanishing", "skeleton", "audio_zoom",
            "mini_dialogue", "context_remix", "minimal_pairs", "story_pack",
            "synonyms_nuance",
        }
        self.assertEqual(set(ex.keys()), expected_keys)
        for key in expected_keys:
            self.assertTrue(len(ex[key]) > 0, f"Exercise {key} should not be empty")

        mods = self.client.get("/api/grammar/modules").json()["modules"]
        self.assertEqual(len(mods), 10)
        for mod in mods:
            self.assertEqual(mod["sub_exercises_count"], 5)
            detail = self.client.get(f"/api/grammar/modules/{mod['slug']}").json()
            self.assertEqual(len(detail["sub_exercises"]), 5)

        strong_res = self.client.get("/api/words?module_slug=strong_verbs").json()
        self.assertGreaterEqual(len(strong_res["words"]), 150)
        rektion_res = self.client.get("/api/words?module_slug=rektion").json()
        self.assertGreaterEqual(len(rektion_res["words"]), 115)

    def test_live_phrase_mistake_radar_and_mp3_export(self):
        self.client.post("/api/words/sync")
        lp = self.client.post(
            "/api/live-phrase",
            json={
                "de": "Der Anwalt hat auf der Straße telefoniert.",
                "uk": "Адвокат розмовляв телефоном на вулиці.",
                "generate_tts": False,
            },
        )
        self.assertEqual(lp.status_code, 200)
        self.assertGreaterEqual(lp.json()["result"]["matched_tokens"], 2)

        self.client.post(
            "/api/exercises/attempt",
            json={
                "exercise_type": "cloze_grammar",
                "is_correct": False,
                "word_lemma": "die Niederlande",
                "grammar_tag": "Dativ Plural (-n)",
            },
        )
        radar = self.client.get("/api/radar").json()
        self.assertEqual(radar["total_errors"], 1)
        self.assertEqual(radar["weak_tags"][0]["grammar_tag"], "Dativ Plural (-n)")

        mp3 = self.client.get("/api/export-mp3?pattern=random_word_3&pause=1.5")
        self.assertEqual(mp3.status_code, 200)
        self.assertEqual(mp3.headers["content-type"], "audio/mpeg")
        self.assertGreater(len(mp3.content), 10000)

    def test_clean_dictionaries_no_sentences_and_source_filters(self):
        self.client.post("/api/words/sync")
        all_data = self.client.get("/api/words").json()
        src_counts = all_data["source_counts"]
        self.assertGreaterEqual(src_counts.get("strong_verbs", 0), 150)
        self.assertGreaterEqual(src_counts.get("preposition_verbs", 0), 115)
        self.assertGreaterEqual(src_counts.get("connectors", 0), 32)
        self.assertGreaterEqual(src_counts.get("questions", 0), 30)
        self.assertGreaterEqual(src_counts.get("pronouns", 0), 24)

        prep_words = self.client.get("/api/words?source_list=preposition_verbs").json()["words"]
        self.assertGreaterEqual(len(prep_words), 115)
        for item in prep_words:
            self.assertNotIn("example_de", item["morphology"])

        all_lemmas = {w["lemma"] for w in all_data["words"]}
        for clutter in ("Es regnet.", "Vorsicht!", "Wenn?", "die Wohnung aufräumen", "sich freuen auf"):
            self.assertNotIn(clutter, all_lemmas)
        for clean_word in ("regnen", "schneien", "wolkig", "bewölkt", "verlassen", "niedrig", "hoch", "genug"):
            self.assertIn(clean_word, all_lemmas)

        self.assertIn("sein", all_lemmas)
        self.assertIn("sein (його)", all_lemmas)

        weihn = self.client.get("/api/words?search=Weihnachten").json()["words"]
        self.assertTrue(weihn)
        self.assertEqual(weihn[0]["pos"], "noun")
