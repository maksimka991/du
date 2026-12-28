import json
from contextlib import closing
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from backend import database, exercise_engine as ee, review
from test_import import LibraryTestCase


class WorkbenchAndArchitectureTests(LibraryTestCase):
    def test_svg_favicon_is_served(self):
        response = self.client.get("/static/favicon.svg")
        self.assertEqual(response.status_code, 200)
        self.assertIn("image/svg+xml", response.headers["content-type"])
        self.assertIn("<svg", response.text)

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

    def test_all_11_context_exercises_and_10_grammar_modules(self):
        self.client.post("/api/words/sync")
        ex_res = self.client.get("/api/exercises/context?ladder=true")
        self.assertEqual(ex_res.status_code, 200)
        ex = ex_res.json()["exercises"]
        expected_keys = {
            "cloze_grammar", "cloze_audio", "cloze_collocation",
            "order_full", "order_clause", "vanishing", "skeleton", "audio_zoom",
            "context_remix", "minimal_pairs", "synonyms_nuance",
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

    def test_api_validation_manual_status_dedup_and_grammar_full_de(self):
        import re

        self.assertEqual(self.client.get("/api/health").json(), {"ok": True})

        # 404 / 422 на неіснуючі ID та невалідні параметри
        self.assertEqual(self.client.patch("/api/words/999999", json={"status": "mastered"}).status_code, 404)
        self.assertEqual(self.client.patch("/api/cards/999999", json={"mastery_level": 2}).status_code, 404)
        self.assertEqual(self.client.patch("/api/words/1", json={"status": "invalid_val"}).status_code, 422)
        self.assertEqual(self.client.get("/api/export-mp3?pattern=evil/../path").status_code, 422)
        self.assertEqual(self.client.post("/api/tts", json={"text": "Hallo", "lang": "fr"}).status_code, 422)
        self.assertEqual(self.client.post("/api/tts", json={"text": "   ", "lang": "de"}).status_code, 400)

        # Ручний статус слова не перезаписується після повторного sync_master_vocabulary
        self.client.post("/api/words/sync")
        words = self.client.get("/api/words?search=Schlüssel").json()["words"]
        self.assertTrue(words)
        wid = words[0]["id"]
        self.assertEqual(self.client.patch(f"/api/words/{wid}", json={"status": "backlog"}).status_code, 200)
        self.client.post("/api/words/sync")
        after_sync = [w for w in self.client.get("/api/words?search=Schlüssel").json()["words"] if w["id"] == wid]
        self.assertEqual(after_sync[0]["status"], "backlog")

        # Дедуплікація Фрази з життя
        lp1 = self.client.post(
            "/api/live-phrase",
            json={"de": "Ich bin heute ruhig.", "uk": "Я сьогодні спокійний.", "generate_tts": False},
        ).json()
        lp2 = self.client.post(
            "/api/live-phrase",
            json={"de": "ich bin heute ruhig.", "uk": "Я сьогодні спокійний.", "generate_tts": False},
        ).json()
        self.assertFalse(lp1["result"]["duplicate"])
        self.assertTrue(lp2["result"]["duplicate"])
        self.assertEqual(lp1["result"]["sentence_id"], lp2["result"]["sentence_id"])

        # Стеля B1 у промпт-білдері (без B1–B2)
        prompt_text = self.client.post(
            "/api/build-prompt",
            json={"mode": "word_list", "category_name": "Тест", "user_input": "der Tisch"},
        ).json()["prompt"]
        self.assertNotIn("B1–B2", prompt_text)

        # Контракт озвучки для всіх 10 граматичних модулів (усі 129 завдань мають чистий full_de)
        mods = self.client.get("/api/grammar/modules").json()["modules"]
        total_checked = 0
        for m in mods:
            detail = self.client.get(f"/api/grammar/modules/{m['slug']}").json()
            for sub in detail["sub_exercises"]:
                for it in sub["items"]:
                    full_de = it.get("full_de", "")
                    self.assertGreaterEqual(len(full_de), 6, f"Short full_de in {m['slug']}/{sub['slug']}: {full_de!r}")
                    self.assertNotIn("___", full_de, f"Unfilled gap in {m['slug']}/{sub['slug']}: {full_de!r}")
                    self.assertNotIn("→", full_de, f"Arrow in {m['slug']}/{sub['slug']}: {full_de!r}")
                    self.assertIsNone(
                        re.search(r"[А-Яа-яІіЇїЄєҐґ]", full_de),
                        f"Cyrillic leaked into TTS in {m['slug']}/{sub['slug']}: {full_de!r}",
                    )
                    total_checked += 1
        self.assertGreaterEqual(total_checked, 125)

    def test_cloze_excludes_non_vocab_darauf_and_constructor_splits_individual_words(self):
        self.client.post("/api/words/sync")
        ex = self.client.get("/api/exercises/context?smart=false").json()["exercises"]

        # 1. Cloze (1–2) маскує лише слова зі словника: ні «darauf», ні «keinen», ні «Nachbar»
        cg_answers = [it["answer"].lower() for it in ex["cloze_grammar"]]
        ca_answers = [it["answer"].lower() for it in ex["cloze_audio"]]
        self.assertTrue(cg_answers)
        self.assertTrue(ca_answers)
        for bad in ("darauf", "keinen", "nachbar"):
            self.assertNotIn(bad, cg_answers)
            self.assertNotIn(bad, ca_answers)
        cg8 = next(it for it in ex["cloze_grammar"] if it.get("sentence_id") == 8)
        self.assertIn("keinen", cg8["de_template"])
        self.assertNotEqual(cg8["answer"].lower(), "keinen")
        ca11 = next(it for it in ex["cloze_audio"] if it.get("sentence_id") == 11)
        self.assertIn("Nachbar", ca11["de_template"])

        # Строга перевірка форм: чуже слово не проходить навіть через артикль, порожній словник → fail-closed
        self.assertFalse(
            ee._token_in_user_vocab({"word": "Nachbar", "popup": {"singular_nom": "der Nachbar"}}, {"der", "schlüssel"})
        )
        self.assertTrue(
            ee._token_in_user_vocab({"word": "Kannst", "popup": {"infinitive": "können"}}, {"können"})
        )
        self.assertFalse(ee._token_in_user_vocab({"word": "ist", "popup": {"infinitive": "sein"}}, set()))
        with patch.object(ee, "_load_user_vocab_forms", return_value=(set(), set())):
            empty_ex = ee.build_context_exercises(smart_sort=False)["exercises"]
        self.assertEqual(empty_ex["cloze_grammar"], [])
        self.assertEqual(empty_ex["cloze_audio"], [])

        # 2. Конструктор (Ex 4): кожне слово окремо (без склеєних пар) і перше не-іменникове слово з малої літери
        ord_items = ex["order_full"]
        self.assertTrue(ord_items)
        for it in ord_items:
            chunks = it["chunks"]
            self.assertGreaterEqual(len(chunks), 3)
            for tile in chunks:
                self.assertNotIn(" ", tile, f"Constructor tile should be a single word, got {tile!r}")
            self.assertTrue(
                chunks[0][0].islower(),
                f"First word tile should be lowercase to avoid spoilers, got {chunks[0]!r} in {it['full_de']!r}",
            )

    def test_audio_cloze_prefers_content_target_and_radar_hides_removed_exercises(self):
        self.client.post("/api/words/sync")
        ex = self.client.get("/api/exercises/context?smart=false").json()["exercises"]

        ca11 = next(it for it in ex["cloze_audio"] if it.get("sentence_id") == 11)
        self.assertEqual(ca11["answer"].lower(), "geholfen")
        self.assertNotEqual(ca11["answer"].lower(), "hat")
        self.assertIn("___", ca11["de_template"])
        # Прямий юніт-тест вибору фокусного токена: ціль картки важливіша за допоміжне дієслово
        tokens = [
            {"word": "hat", "pos": "verb", "popup": {"infinitive": "haben"}},
            {"word": "Schloss", "pos": "noun_m", "popup": {"singular_nom": "das Schloss"}},
            {"word": "geholfen", "pos": "verb", "popup": {"infinitive": "helfen"}},
        ]
        picked = ee._pick_audio_focus_token(tokens, "helfen")
        self.assertEqual(picked["word"], "geholfen")

        # Старі типи видалених вправ не потрапляють у радар і загальні підсумки
        with closing(database.get_connection()) as conn, conn:
            conn.execute(
                "INSERT INTO error_log (exercise_type, module_slug, word_lemma, grammar_tag, is_correct, created_at) VALUES (?, '', '', '', 0, ?)",
                ("story_pack", "2026-01-01T00:00:00+00:00"),
            )
            conn.execute(
                "INSERT INTO error_log (exercise_type, module_slug, word_lemma, grammar_tag, is_correct, created_at) VALUES (?, '', '', '', 0, ?)",
                ("cloze_grammar", "2026-01-01T00:00:00+00:00"),
            )
        radar = self.client.get("/api/radar").json()
        self.assertEqual(radar["total_attempts"], 1)
        self.assertEqual([r["exercise_type"] for r in radar["by_exercise"]], ["cloze_grammar"])
        self.assertEqual(ee.format_exercise_label("story_pack"), "🗑 Видалена вправа")

        # Weak tag граматики отримує клікабельну ціль
        sub = self.client.get("/api/grammar/modules/strong_verbs").json()["sub_exercises"][0]
        res = self.client.post(
            "/api/exercises/attempt",
            json={
                "exercise_type": "grammar:strong_verbs:vowel_shift",
                "is_correct": False,
                "module_slug": "strong_verbs",
                "grammar_tag": sub["title"],
                "item_key": sub["items"][0]["item_key"],
            },
        )
        self.assertEqual(res.status_code, 200)
        radar2 = self.client.get("/api/radar").json()
        tag_row = next(r for r in radar2["weak_tags"] if r["grammar_tag"] == sub["title"])
        self.assertEqual(tag_row["target"]["module_slug"], "strong_verbs")
        self.assertEqual(tag_row["target"]["sub_slug"], sub["slug"])

    def test_exercise_ratings_progress_export_import_and_csv_export(self):
        # Оцінки тест-драйву зберігаються на сервері
        res = self.client.post("/api/exercise-ratings", json={"exercise_key": "cloze_grammar", "rating": "like"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.client.get("/api/exercise-ratings").json()["ratings"], {"cloze_grammar": "like"})
        self.assertEqual(
            self.client.post("/api/exercise-ratings", json={"exercise_key": "cloze_grammar"}).status_code,
            200,
        )
        self.assertEqual(self.client.get("/api/exercise-ratings").json()["ratings"], {})
        self.assertEqual(
            self.client.post(
                "/api/exercise-ratings", json={"exercise_key": "cloze_grammar", "rating": "bad"}
            ).status_code,
            422,
        )

        # Експорт → зміна → імпорт повертає оцінку й прогрес
        self.client.post("/api/exercise-ratings", json={"exercise_key": "cloze_grammar", "rating": "like"})
        exported = self.client.get("/api/progress/export").json()
        self.assertEqual(exported["version"], 1)
        self.assertEqual(
            [r["rating"] for r in exported["exercise_ratings"] if r["exercise_key"] == "cloze_grammar"],
            ["like"],
        )
        self.client.post("/api/exercise-ratings", json={"exercise_key": "cloze_grammar"})
        # Імпорт старого бекапу з видаленими типами (story_pack) має їх відфільтрувати
        exported_with_legacy = dict(exported)
        exported_with_legacy["item_progress"] = list(exported.get("item_progress") or []) + [
            {"item_key": "wb:story_pack:story_oct_10", "exercise_type": "story_pack", "needs_review": 1}
        ]
        imp = self.client.post("/api/progress/import", json=exported_with_legacy)
        self.assertEqual(imp.status_code, 200, imp.text)
        self.assertGreaterEqual(imp.json()["import"]["skipped"], 1)
        self.assertNotIn("wb:story_pack:story_oct_10", database.get_item_progress_map())
        self.assertEqual(self.client.get("/api/exercise-ratings").json()["ratings"], {"cloze_grammar": "like"})
        self.assertEqual(
            self.client.post("/api/progress/import", json={"version": 99}).status_code,
            400,
        )

        # CSV/Anki-експорт віддає речення карток
        csv_res = self.client.get("/api/export-csv")
        self.assertEqual(csv_res.status_code, 200)
        self.assertIn("text/csv", csv_res.headers["content-type"])
        csv_text = csv_res.content.decode("utf-8-sig")
        self.assertIn("headword,translation,level,de,uk,audio_de_normal", csv_text)
        cards = self.client.get("/api/cards").json()["cards"]
        self.assertIn(cards[0]["sentences"][0]["de"], csv_text)

    def test_static_content_quality_levels_and_category_filtering(self):
        import re
        from backend import grammar_catalog as gc

        allowed_levels = {"A1", "A2", "B1"}
        comma_splice_re = re.compile(r",\s+(ich|wir|du|er|sie|es|man|ihr)\s+[a-zäöüß]+", re.IGNORECASE)
        sub_conj_re = re.compile(
            r"\b(weil|dass|obwohl|wenn|bevor|damit|als|da|ob|falls|während|nachdem|sobald|sodass|deshalb|trotzdem|denn|aber|oder|und|sonst)\b",
            re.IGNORECASE,
        )

        for name, items in [
            ("collocations", gc.COLLOCATION_ITEMS),
            ("remix", gc.CONTEXT_REMIX_ITEMS),
            ("minimal_pairs", gc.MINIMAL_PAIRS_ITEMS),
            ("synonyms", ee.SYNONYM_NUANCE_ITEMS),
        ]:
            for it in items:
                self.assertIn(it.get("level"), allowed_levels, f"Missing/invalid level in {name}/{it.get('id')}")

        # Усі колокації мають валідні choices і без comma splice
        for it in gc.COLLOCATION_ITEMS:
            self.assertIn(it["answer"], it["choices"])
            self.assertEqual(len(it["choices"]), len(set(it["choices"])))
            full = it["de_template"].replace("___", it["answer"])
            if comma_splice_re.search(full):
                self.assertRegex(full, sub_conj_re, f"Comma splice in {it['id']}: {full}")

        # Усі синоніми: answer в options, кожен option пояснений у nuances, без comma splice
        for it in ee.SYNONYM_NUANCE_ITEMS:
            opts = it["options"]
            self.assertIn(it["answer"], opts)
            self.assertEqual(len(opts), len(set(opts)))
            nuance_blob = " ".join(n["word"].lower() for n in it.get("nuances", []))
            for opt in opts:
                base = opt.lower()
                self.assertTrue(
                    base in nuance_blob or base.rstrip("erns") in nuance_blob,
                    f"Option {opt!r} missing from nuances in {it['id']}",
                )
            if comma_splice_re.search(it["full_de"]):
                self.assertRegex(it["full_de"], sub_conj_re, f"Comma splice in {it['id']}: {it['full_de']}")

        # Фільтр категорій чесно звужує статичні вправи, а не повертає повний список
        self.client.post("/api/words/sync")
        all_ex = self.client.get("/api/exercises/context?smart=false").json()["exercises"]
        cat_ex = self.client.get(
            "/api/exercises/context?smart=false&category=Дієслова%20з%20керуванням%20·%20Прийменникові"
        ).json()["exercises"]
        self.assertLess(len(cat_ex["cloze_collocation"]), len(all_ex["cloze_collocation"]))
        self.assertLess(len(cat_ex["context_remix"]), len(all_ex["context_remix"]))
        self.assertLess(len(cat_ex["minimal_pairs"]), len(all_ex["minimal_pairs"]))
        self.assertLess(len(cat_ex["synonyms_nuance"]), len(all_ex["synonyms_nuance"]))

    def test_progress_import_rejects_bad_shapes_atomically_and_normalizes_utc(self):
        card = self.client.get("/api/cards").json()["cards"][0]
        card_id = card["id"]
        self.assertEqual(
            self.client.post(f"/api/review/{card_id}", json={"rating": "good"}).status_code,
            200,
        )
        before = self.client.get("/api/progress/export").json()

        malformed = {**before, "review_state": {"not": "a list"}}
        rejected = self.client.post("/api/progress/import", json=malformed)
        self.assertEqual(rejected.status_code, 400, rejected.text)
        after = self.client.get("/api/progress/export").json()
        for collection in ("review_state", "review_history", "item_progress", "error_log", "exercise_ratings"):
            self.assertEqual(after[collection], before[collection], collection)

        malformed_number = {**before, "review_state": [
            {**before["review_state"][0], "mastery_stage": "not-a-number"}
        ]}
        rejected_number = self.client.post("/api/progress/import", json=malformed_number)
        self.assertEqual(rejected_number.status_code, 400, rejected_number.text)
        self.assertEqual(
            self.client.get("/api/progress/export").json()["review_state"],
            before["review_state"],
        )

        malformed_timestamp = {**before, "review_state": [
            {**before["review_state"][0], "due_at": "tomorrow, probably"}
        ]}
        rejected_timestamp = self.client.post("/api/progress/import", json=malformed_timestamp)
        self.assertEqual(rejected_timestamp.status_code, 400, rejected_timestamp.text)
        self.assertEqual(
            self.client.get("/api/progress/export").json()["review_state"],
            before["review_state"],
        )

        shifted = {**before, "review_state": [
            {**before["review_state"][0], "due_at": "2026-03-01T12:00:00+02:00"}
        ]}
        imported = self.client.post("/api/progress/import", json=shifted)
        self.assertEqual(imported.status_code, 200, imported.text)
        normalized = self.client.get("/api/progress/export").json()["review_state"][0]["due_at"]
        self.assertEqual(normalized, "2026-03-01T10:00:00+00:00")

    def test_progress_import_skips_ambiguous_headword_fallback(self):
        first = self.client.get("/api/cards").json()["cards"][0]
        duplicate_pack = {
            "pack_title": "Картка з однаковою лемою",
            "category": "Інша категорія для мапінгу",
            "cards": [{
                "headword": first["headword"],
                "translation": first["translation"],
                "sentences": [{"level": "просте", "de": "Der Schlüssel ist da.", "uk": "Ключ тут."}],
            }],
        }
        added = self.send(json.dumps(duplicate_pack))
        self.assertEqual(added.status_code, 200, added.text)
        backup = {
            "version": 1,
            "review_state": [{
                "card_headword": first["headword"],
                "card_category": "Категорія, якої немає",
                "due_at": "2026-03-01T00:00:00+00:00",
                "interval_minutes": 1440,
                "recall_streak": 1,
                "mastery_stage": 1,
            }],
        }
        imported = self.client.post("/api/progress/import", json=backup)
        self.assertEqual(imported.status_code, 200, imported.text)
        self.assertEqual(imported.json()["import"]["skipped"], 1)
        with closing(database.get_connection()) as conn:
            rows = conn.execute(
                "SELECT COUNT(*) FROM review_state WHERE card_id IN "
                "(SELECT id FROM cards WHERE headword = ?)",
                (first["headword"],),
            ).fetchone()
        self.assertEqual(rows[0], 0)
