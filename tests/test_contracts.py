import json
import os
import unittest
from contextlib import closing
from datetime import datetime, timezone
from unittest.mock import patch

from backend import database, srs
from backend.pack import normalize_sentence_level, parse_pack
from test_import import LibraryTestCase


class ContractTests(LibraryTestCase):
    def test_sentence_level_rejects_above_b1_and_garbage(self):
        self.assertEqual(normalize_sentence_level("просте"), "просте")
        self.assertEqual(normalize_sentence_level("a1"), "A1")
        self.assertEqual(normalize_sentence_level("B1"), "B1")
        for bad in ("B2", "B2+", "C1", "C2", "hardcore", ""):
            with self.assertRaises(ValueError):
                normalize_sentence_level(bad)

        bad_pack = json.dumps(
            {
                "pack_title": "Test",
                "category": "Test",
                "pack_type": "word_list",
                "cards": [
                    {
                        "headword": "der Schlüssel",
                        "translation": "ключ",
                        "sentences": [
                            {"level": "C1", "de": "Wo ist mein Schlüssel?", "uk": "Де мій ключ?"}
                        ],
                    }
                ],
            }
        )
        with self.assertRaises(ValueError):
            parse_pack(bad_pack)

        # Явна активація теж відхиляє B2/C1
        self.client.post("/api/words/sync")
        word = self.client.get("/api/words", params={"search": "allerdings"}).json()["words"][0]
        resp = self.client.post(
            f"/api/words/{word['id']}/activate",
            json={
                "generate_tts": False,
                "sentences": [
                    {"de": "Allerdings habe ich kein Geld.", "uk": "Щоправда, грошей немає.", "level": "B2+"}
                ],
            },
        )
        self.assertEqual(resp.status_code, 400)

    def test_synonyms_nuance_does_not_mutate_card_srs_stage(self):
        with closing(database.get_connection()) as conn:
            card = conn.execute("SELECT id, headword FROM cards ORDER BY id ASC LIMIT 1").fetchone()
            before = conn.execute(
                "SELECT mastery_stage FROM review_state WHERE card_id = ?", (card["id"],)
            ).fetchone()
        stage_before = int(before["mastery_stage"]) if before else 0

        res = self.client.post(
            "/api/exercises/attempt",
            json={
                "exercise_type": "synonyms_nuance",
                "is_correct": True,
                "word_lemma": card["headword"],
                "item_key": "wb:synonyms_nuance:syn_1",
            },
        )
        self.assertEqual(res.status_code, 200, res.text)
        with closing(database.get_connection()) as conn:
            after = conn.execute(
                "SELECT mastery_stage FROM review_state WHERE card_id = ?", (card["id"],)
            ).fetchone()
            ip = conn.execute(
                "SELECT streak FROM item_progress WHERE item_key = 'wb:synonyms_nuance:syn_1'"
            ).fetchone()
        stage_after = int(after["mastery_stage"]) if after else 0
        self.assertEqual(stage_after, stage_before)
        self.assertIsNotNone(ip)
        self.assertEqual(ip["streak"], 1)

    def test_learning_day_respects_du_timezone_midnight(self):
        late_utc = datetime(2026, 12, 29, 23, 30, 0, tzinfo=timezone.utc)
        with patch.dict(os.environ, {"DU_TIMEZONE": "UTC"}):
            self.assertEqual(srs.learning_day_str(late_utc), "2026-12-29")
        with patch.dict(os.environ, {"DU_TIMEZONE": "UTC+2"}):
            self.assertEqual(srs.learning_day_str(late_utc), "2026-12-30")
        with patch.dict(os.environ, {"DU_TIMEZONE": "UTC-5"}):
            self.assertEqual(srs.learning_day_str(late_utc), "2026-12-29")


if __name__ == "__main__":
    unittest.main()
