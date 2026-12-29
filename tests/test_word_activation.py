import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from backend import database, tatoeba_service, word_activation
from test_import import LibraryTestCase


def _build_temp_tatoeba(root: Path, sentences: list[tuple[str, str]]) -> Path:
    deu = root / "deu.tsv"
    ukr = root / "ukr.tsv"
    links = root / "links.csv"
    db_path = root / "tatoeba.db"
    deu_lines = []
    ukr_lines = []
    link_lines = []
    for idx, (de, uk) in enumerate(sentences, start=1):
        deu_lines.append(f"{idx}\tdeu\t{de}")
        ukr_lines.append(f"{100 + idx}\tukr\t{uk}")
        link_lines.append(f"{idx}\t{100 + idx}")
    deu.write_text("\n".join(deu_lines) + "\n", encoding="utf-8")
    ukr.write_text("\n".join(ukr_lines) + "\n", encoding="utf-8")
    links.write_text("\n".join(link_lines) + "\n", encoding="utf-8")
    tatoeba_service.build_tatoeba_index_from_files(
        deu_path=deu,
        ukr_path=ukr,
        links_path=links,
        db_path=db_path,
        min_popularity=1,
    )
    return db_path


class WordActivationTests(LibraryTestCase):
    def _word(self, term: str) -> dict:
        words = self.client.get("/api/words", params={"search": term}).json()["words"]
        self.assertTrue(words, f"Слово «{term}» не знайдено у синхронізованому словнику")
        return words[0]

    def test_activate_word_with_tatoeba_auto_mode(self):
        self.client.post("/api/words/sync")
        word = self._word("allerdings")
        self.assertEqual(word["status"], "backlog")

        with tempfile.TemporaryDirectory() as tmp:
            db_path = _build_temp_tatoeba(
                Path(tmp),
                [
                    ("Allerdings habe ich kein Geld.", "Щоправда, у мене немає грошей."),
                    ("Allerdings ist das nicht mein Problem.", "Щоправда, це не моя проблема."),
                    ("Allerdings kann ich heute nicht kommen.", "Щоправда, я не можу прийти сьогодні."),
                ],
            )
            with patch.object(tatoeba_service, "TATOEBA_DB_PATH", db_path):
                draft_resp = self.client.get(f"/api/words/{word['id']}/draft-card")
                self.assertEqual(draft_resp.status_code, 200)
                draft = draft_resp.json()
                self.assertEqual(draft["mode"], "auto")
                self.assertTrue(draft["auto_available"])
                self.assertEqual(len(draft["sentences"]), 3)
                self.assertTrue(all(s["uk"] for s in draft["sentences"]))

                act_resp = self.client.post(
                    f"/api/words/{word['id']}/activate",
                    json={"generate_tts": False},
                )
                self.assertEqual(act_resp.status_code, 200, act_resp.text)
                activated = act_resp.json()
                self.assertTrue(activated["ok"])
                self.assertFalse(activated["already_active"])
                self.assertEqual(len(activated["sentence_ids"]), 3)

                updated = self._word("allerdings")
                self.assertEqual(updated["status"], "learning")
                self.assertTrue(updated.get("has_card"))

                cards = self.client.get("/api/cards", params={"search": "allerdings"}).json()["cards"]
                self.assertEqual(len(cards), 1)
                sentences = cards[0]["sentences"]
                self.assertEqual(len(sentences), 3)
                tokens = sentences[0]["tokens"]
                self.assertTrue(tokens)
                focus_tokens = [t for t in tokens if "allerdings" in t["word"].lower()]
                self.assertTrue(focus_tokens)
                self.assertTrue(focus_tokens[0].get("popup"))

                again = self.client.post(
                    f"/api/words/{word['id']}/activate",
                    json={"generate_tts": False},
                )
                self.assertEqual(again.status_code, 200)
                self.assertTrue(again.json()["already_active"])
                self.assertEqual(again.json()["card_id"], activated["card_id"])

    def test_activate_word_without_tatoeba_requires_draft_or_explicit_sentences(self):
        self.client.post("/api/words/sync")
        word = self._word("allerdings")

        with tempfile.TemporaryDirectory() as tmp:
            missing_db = Path(tmp) / "missing.db"
            with patch.object(tatoeba_service, "TATOEBA_DB_PATH", missing_db):
                draft_resp = self.client.get(f"/api/words/{word['id']}/draft-card")
                self.assertEqual(draft_resp.status_code, 200)
                draft = draft_resp.json()
                self.assertFalse(draft["tatoeba_ready"])
                self.assertEqual(draft["mode"], "draft")
                self.assertEqual(draft["sentences"], [])

                no_sentences = self.client.post(
                    f"/api/words/{word['id']}/activate",
                    json={"generate_tts": False},
                )
                self.assertEqual(no_sentences.status_code, 400)

                explicit = self.client.post(
                    f"/api/words/{word['id']}/activate",
                    json={
                        "generate_tts": False,
                        "sentences": [
                            {"de": "Allerdings habe ich kein Geld.", "uk": "Щоправда, у мене немає грошей.", "level": "A1"}
                        ],
                    },
                )
                self.assertEqual(explicit.status_code, 200, explicit.text)
                self.assertEqual(len(explicit.json()["sentence_ids"]), 1)

                cards = self.client.get("/api/cards", params={"search": "allerdings"}).json()["cards"]
                self.assertEqual(len(cards), 1)
                self.assertEqual(cards[0]["sentences"][0]["de"], "Allerdings habe ich kein Geld.")

                batch = self.client.post(
                    "/api/words/activate-batch",
                    json={"limit": 2, "generate_tts": False},
                )
                self.assertEqual(batch.status_code, 200)
                self.assertTrue(batch.json()["ok"])
                self.assertEqual(batch.json()["activated_count"], 0)

    def test_mark_word_as_known_sets_manual_mastered(self):
        self.client.post("/api/words/sync")
        word = self._word("Schlüssel")
        resp = self.client.patch(f"/api/words/{word['id']}", json={"status": "mastered"})
        self.assertEqual(resp.status_code, 200)
        with closing(database.get_connection()) as conn:
            row = conn.execute(
                "SELECT status, status_manual FROM words WHERE id = ?", (word["id"],)
            ).fetchone()
        self.assertEqual(row["status"], "mastered")
        self.assertEqual(row["status_manual"], 1)

    def test_activate_word_with_existing_imported_card_is_idempotent(self):
        self.client.post("/api/words/sync")
        word = self._word("Schlüssel")
        cards_before = self.client.get("/api/cards", params={"search": "Schlüssel"}).json()["cards"]
        self.assertTrue(cards_before)
        resp = self.client.post(
            f"/api/words/{word['id']}/activate",
            json={"generate_tts": False},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertTrue(data["already_active"])
        self.assertEqual(data["card_id"], cards_before[0]["id"])
        cards_after = self.client.get("/api/cards", params={"search": "Schlüssel"}).json()["cards"]
        self.assertEqual(len(cards_after), len(cards_before))

    def test_activate_batch_scans_beyond_first_40_candidates(self):
        self.client.post("/api/words/sync")
        calls = []

        def fake_activate(word_id, sentences=None, generate_tts=True, sync_vocab=True):
            calls.append(word_id)
            if len(calls) <= 40:
                raise word_activation.ActivationNeedsDraft("skip")
            return {
                "ok": True,
                "card_id": 999,
                "already_active": False,
                "sentence_ids": [1],
                "word_lemma": f"w{word_id}",
                "sentences_count": 1,
                "tts_pending": False,
            }

        with patch.object(word_activation, "get_tatoeba_status", return_value={"ready": True}), patch.object(
            word_activation, "activate_word", side_effect=fake_activate
        ), patch.object(word_activation, "sync_master_vocabulary") as sync_mock:
            res = word_activation.activate_batch(limit=1, generate_tts=False)

        self.assertEqual(res["activated_count"], 1)
        self.assertEqual(len(calls), 41)
        sync_mock.assert_called_once()

    def test_activate_word_auto_translates_popular_de_without_tatoeba_uk(self):
        self.client.post("/api/words/sync")
        word = self._word("allerdings")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            deu = root / "deu.tsv"
            ukr = root / "ukr.tsv"
            links = root / "links.csv"
            db_path = root / "tatoeba.db"
            # 3 popular German sentences with ZERO Ukrainian translations in Tatoeba
            deu.write_text(
                "\n".join(
                    [
                        "1\tdeu\tAllerdings habe ich kein Geld.",
                        "2\tdeu\tAllerdings ist das heute nicht mein Problem.",
                        "3\tdeu\tAllerdings kann ich heute Abend leider wirklich nicht zu dir kommen.",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            ukr.write_text("", encoding="utf-8")
            links.write_text("1\t901\n1\t902\n2\t903\n2\t904\n3\t905\n3\t906\n", encoding="utf-8")
            tatoeba_service.build_tatoeba_index_from_files(
                deu_path=deu, ukr_path=ukr, links_path=links, db_path=db_path, min_popularity=1
            )

            with (
                patch.object(tatoeba_service, "TATOEBA_DB_PATH", db_path),
                patch(
                    "backend.translate_service.translate_de_to_uk",
                    side_effect=lambda txt, **_: f"УКР: {txt}",
                ),
            ):
                draft = self.client.get(f"/api/words/{word['id']}/draft-card").json()
                self.assertEqual(draft["mode"], "auto")
                self.assertEqual(draft["auto_translated_count"], 3)
                self.assertTrue(all(s["uk"].startswith("УКР: ") for s in draft["sentences"]))

                act = self.client.post(f"/api/words/{word['id']}/activate", json={"generate_tts": False})
                self.assertEqual(act.status_code, 200, act.text)
                self.assertEqual(len(act.json()["sentence_ids"]), 3)
                self.assertEqual(act.json()["auto_translated_count"], 3)
                saved_cards = self.client.get("/api/cards", params={"search": "allerdings"}).json()["cards"]
                self.assertTrue(all(s.get("uk_source") == "auto" for s in saved_cards[0]["sentences"]))

            # Offline fallback: if translator returns "", mode degrades gracefully to "draft"
            other_word = self._word("Bahnhof")
            with (
                patch.object(tatoeba_service, "TATOEBA_DB_PATH", db_path),
                patch.object(
                    word_activation,
                    "_tatoeba_candidates",
                    return_value=(
                        True,
                        [
                            {"de": "Wo ist der Bahnhof?", "uk": "", "en": "Where is the station?", "popularity": 27, "score": 12.0, "word_count": 4, "level": "A1"},
                            {"de": "Ich gehe jetzt zum Bahnhof.", "uk": "", "en": "I go to the station.", "popularity": 15, "score": 11.0, "word_count": 5, "level": "A1"},
                            {"de": "Wie komme ich am schnellsten zum Bahnhof?", "uk": "", "en": "How do I get to the station?", "popularity": 12, "score": 10.5, "word_count": 7, "level": "A2"},
                        ],
                    ),
                ),
                patch("backend.translate_service.translate_de_to_uk", return_value=""),
            ):
                offline_draft = self.client.get(f"/api/words/{other_word['id']}/draft-card").json()
                self.assertEqual(offline_draft["mode"], "draft")
                self.assertEqual(len(offline_draft["sentences"]), 3)

    def test_separable_verb_tokenization_and_no_fake_first_word_fallback(self):
        self.client.post("/api/words/sync")
        aufstehen = self._word("aufstehen")

        # 1. Відокремлюване дієслово у рамці: «Ich stehe jeden Tag früh auf.»
        act_sep = self.client.post(
            f"/api/words/{aufstehen['id']}/activate",
            json={
                "generate_tts": False,
                "sentences": [
                    {
                        "de": "Ich stehe jeden Tag früh auf.",
                        "uk": "Я встаю щодня рано.",
                        "level": "A1",
                    }
                ],
            },
        )
        self.assertEqual(act_sep.status_code, 200, act_sep.text)
        cards = self.client.get("/api/cards", params={"search": "aufstehen"}).json()["cards"]
        tokens = cards[0]["sentences"][0]["tokens"]
        by_word = {t["word"]: t for t in tokens}
        self.assertIn("stehe", by_word)
        self.assertIn("auf", by_word)
        self.assertEqual(by_word["stehe"]["lemma"], aufstehen["lemma"])
        self.assertEqual(by_word["auf"]["lemma"], aufstehen["lemma"])
        self.assertEqual(by_word["stehe"].get("frame_id"), "sep_1")
        self.assertEqual(by_word["auf"].get("frame_id"), "sep_1")
        # Перше слово «Ich» НЕ має отримати фальшиву лему «aufstehen»
        if "Ich" in by_word:
            self.assertNotEqual(by_word["Ich"]["lemma"], aufstehen["lemma"])

        # 2. Речення БЕЗ цільового слова — жодного фальшивого фокус-токена на першому слові
        bahnhof = self._word("Bahnhof")
        act_miss = self.client.post(
            f"/api/words/{bahnhof['id']}/activate",
            json={
                "generate_tts": False,
                "sentences": [
                    {
                        "de": "Das Wetter ist heute angenehm.",
                        "uk": "Погода сьогодні приємна.",
                        "level": "A1",
                    }
                ],
            },
        )
        self.assertEqual(act_miss.status_code, 200, act_miss.text)
        b_cards = self.client.get("/api/cards", params={"search": "Bahnhof"}).json()["cards"]
        b_tokens = b_cards[0]["sentences"][0]["tokens"]
        self.assertFalse(
            any(t["word"] == "Das" and t["lemma"] == bahnhof["lemma"] for t in b_tokens),
            f"Фальшивий фолбек на першому слові не має спрацьовувати: {b_tokens}",
        )


if __name__ == "__main__":
    unittest.main()
