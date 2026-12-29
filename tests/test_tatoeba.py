import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import app as app_module
from backend import tatoeba_service


class TatoebaServiceTests(unittest.TestCase):
    def test_cefr_level_filter(self):
        self.assertEqual(tatoeba_service.estimate_cefr_level("Wo ist mein Schlüssel?"), "A1")
        self.assertEqual(
            tatoeba_service.estimate_cefr_level("Ich warte schon lange auf den Bus."),
            "A1",
        )
        self.assertEqual(
            tatoeba_service.estimate_cefr_level("Kannst du mir bitte sagen, wann der Zug abfährt?"),
            "A2",
        )
        self.assertEqual(
            tatoeba_service.estimate_cefr_level(
                "Obgleich die Voraussetzungen günstig waren, blieb das Ergebnis keineswegs überzeugend."
            ),
            "B2+",
        )

    def test_build_fts5_and_search_popularity_b1_and_forms(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            deu = root / "deu.tsv"
            ukr = root / "ukr.tsv"
            eng = root / "eng.tsv"
            links = root / "links.csv"
            db_path = root / "tatoeba.db"

            deu.write_text(
                "\n".join(
                    [
                        "1\tdeu\tWo ist mein Schlüssel?",
                        "2\tdeu\tTom hat seinen Schlüssel verloren.",
                        "3\tdeu\tIch warte auf den Bus am Bahnhof.",
                        "4\tdeu\tObgleich ich lange auf den Bus wartete, kam er keineswegs pünktlich.",
                        "5\tdeu\tEr gab mir gestern ein gutes Buch.",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            ukr.write_text(
                "\n".join(
                    [
                        "101\tukr\tДе мій ключ?",
                        "103\tukr\tЯ чекаю на автобус на вокзалі.",
                        "105\tukr\tВін дав мені вчора хорошу книгу.",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            eng.write_text("202\teng\tTom lost his key.\n", encoding="utf-8")
            links.write_text(
                "\n".join(
                    [
                        "1\t101",
                        "1\t9001",
                        "1\t9002",
                        "1\t9003",
                        "2\t202",
                        "3\t103",
                        "3\t9010",
                        "4\t9020",
                        "5\t105",
                        "5\t9030",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            status = tatoeba_service.build_tatoeba_index_from_files(
                deu_path=deu,
                ukr_path=ukr,
                eng_path=eng,
                links_path=links,
                db_path=db_path,
                min_popularity=1,
            )
            self.assertTrue(status["ready"])
            self.assertEqual(status["total_sentences"], 5)
            self.assertEqual(status["with_uk"], 3)
            self.assertEqual(status["b1_or_lower"], 4)

            # 1. Popularity + UK + non-Tom ranking for "der Schlüssel"
            res = tatoeba_service.search_tatoeba("der Schlüssel", max_level="B1", db_path=db_path)
            self.assertEqual(len(res["results"]), 2)
            self.assertEqual(res["results"][0]["de"], "Wo ist mein Schlüssel?")
            self.assertEqual(res["results"][0]["uk"], "Де мій ключ?")
            self.assertEqual(res["results"][0]["popularity"], 4)

            # 2. Preposition + B2+ exclusion + user vocab overlap
            res_wait = tatoeba_service.search_tatoeba(
                "warten auf + Akk.",
                extra_forms=["warte", "wartete"],
                max_level="B1",
                user_vocab_lemmas={"bahnhof", "schlüssel"},
                db_path=db_path,
            )
            self.assertEqual(len(res_wait["results"]), 1)
            self.assertEqual(res_wait["results"][0]["de"], "Ich warte auf den Bus am Bahnhof.")
            self.assertIn("bahnhof", res_wait["results"][0]["overlap_words"])

            # 3. Strong verb inflected form lookup ("geben" -> finds "gab")
            res_geben = tatoeba_service.search_tatoeba(
                "geben",
                extra_forms=["er gibt", "gab", "hat gegeben"],
                max_level="B1",
                db_path=db_path,
            )
            self.assertEqual(len(res_geben["results"]), 1)
            self.assertEqual(res_geben["results"][0]["de"], "Er gab mir gestern ein gutes Buch.")

            # 4. API endpoints with patched TATOEBA_DB_PATH
            with patch.object(tatoeba_service, "TATOEBA_DB_PATH", db_path):
                client = TestClient(app_module.app)
                st_resp = client.get("/api/tatoeba/status")
                self.assertEqual(st_resp.status_code, 200)
                self.assertTrue(st_resp.json()["ready"])

                search_resp = client.get("/api/tatoeba/search", params={"q": "der Schlüssel", "max_level": "B1"})
                self.assertEqual(search_resp.status_code, 200)
                self.assertEqual(search_resp.json()["results"][0]["de"], "Wo ist mein Schlüssel?")

    def test_search_terms_cleanup_placeholders_and_reflexive_shortcut(self):
        self.assertEqual(
            tatoeba_service._extract_search_terms("s. ängstigen"),
            (["ängstigen"], None),
        )
        self.assertEqual(
            tatoeba_service._extract_search_terms("jemanden zum Wahnsinn bringen"),
            (["zum Wahnsinn bringen"], None),
        )
        self.assertEqual(
            tatoeba_service._extract_search_terms("etwas zum Wahnsinn bringen"),
            (["zum Wahnsinn bringen"], None),
        )

    def test_phrase_placeholder_and_stale_b2_runtime_reevaluation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            deu = root / "deu.tsv"
            ukr = root / "ukr.tsv"
            links = root / "links.csv"
            db_path = root / "tatoeba.db"

            deu.write_text(
                "\n".join(
                    [
                        "1\tdeu\tEr will mich zum Wahnsinn bringen.",
                        "2\tdeu\tAllerdings habe ich kein Geld.",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            ukr.write_text(
                "\n".join(
                    [
                        "11\tukr\tВін хоче довести мене до божевілля.",
                        "12\tukr\tЩоправда, у мене немає грошей.",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            links.write_text("1\t11\n2\t12\n", encoding="utf-8")

            tatoeba_service.build_tatoeba_index_from_files(
                deu_path=deu,
                ukr_path=ukr,
                links_path=links,
                db_path=db_path,
                min_popularity=1,
            )

            # Імітуємо застарілий level_est='B2+' для «allerdings» у read-only базі.
            import sqlite3

            conn = sqlite3.connect(db_path)
            conn.execute("UPDATE deu_sentences SET level_est = 'B2+' WHERE text LIKE 'Allerdings%'")
            conn.commit()
            conn.close()

            res_phrase = tatoeba_service.search_tatoeba(
                "jemanden zum Wahnsinn bringen", max_level="B1", db_path=db_path
            )
            self.assertEqual(len(res_phrase["results"]), 1)
            self.assertEqual(res_phrase["results"][0]["de"], "Er will mich zum Wahnsinn bringen.")

            res_allerdings = tatoeba_service.search_tatoeba("allerdings", max_level="B1", db_path=db_path)
            self.assertEqual(len(res_allerdings["results"]), 1)
            self.assertEqual(res_allerdings["results"][0]["level"], "A1")
            self.assertEqual(res_allerdings["results"][0]["de"], "Allerdings habe ich kein Geld.")

    def test_frequency_first_beats_uk_translation_and_penalizes_old_spelling(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            deu = root / "deu.tsv"
            ukr = root / "ukr.tsv"
            links = root / "links.csv"
            db_path = root / "tatoeba.db"

            deu.write_text(
                "\n".join(
                    [
                        "1\tdeu\tWann ist die Hochzeit genau?",
                        "2\tdeu\tDie Frau weint vor der Hochzeit.",
                        "3\tdeu\tIch weiß, daß die Hochzeit bald ist.",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            ukr.write_text(
                "\n".join(
                    [
                        "102\tukr\tЖінка плаче перед весіллям.",
                        "103\tukr\tЯ знаю, що весілля скоро.",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            # Sentence 1 has NO UK translation, but high popularity (15 links)
            link_rows = [f"1\t{9000 + i}" for i in range(15)]
            # Sentence 2 has UK translation, low popularity (2 links)
            link_rows += ["2\t102", "2\t8001"]
            # Sentence 3 has old spelling "daß" and UK translation (4 links)
            link_rows += ["3\t103", "3\t8101", "3\t8102", "3\t8103"]
            links.write_text("\n".join(link_rows) + "\n", encoding="utf-8")

            tatoeba_service.build_tatoeba_index_from_files(
                deu_path=deu,
                ukr_path=ukr,
                links_path=links,
                db_path=db_path,
                min_popularity=1,
            )

            res = tatoeba_service.search_tatoeba("Hochzeit", max_level="B1", db_path=db_path)
            self.assertEqual(len(res["results"]), 3)
            # Most popular German phrase MUST rank #1 even without Ukrainian translation
            self.assertEqual(res["results"][0]["de"], "Wann ist die Hochzeit genau?")
            self.assertEqual(res["results"][0]["uk"], "")
            # Old pre-1996 spelling "daß" must rank last
            self.assertEqual(res["results"][-1]["de"], "Ich weiß, daß die Hochzeit bald ist.")


if __name__ == "__main__":
    unittest.main()
