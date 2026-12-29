from datetime import datetime, timedelta, timezone
from contextlib import closing

from backend import database
from backend.exercise_engine import WORD_MASTERY_EXERCISES
from backend.srs import exercise_group
from backend.vocab_parser import normalize_lemma
from test_import import LibraryTestCase


class ProgressAndZashkvarTests(LibraryTestCase):
    def setUp(self):
        super().setUp()
        self.client.post("/api/words/sync")

    def _word_items_by_group(self, hw):
        norm_hw = normalize_lemma(hw)
        ctx = self.client.get("/api/exercises/context?smart=false").json()["exercises"]
        by_group = {}
        for ex_key in WORD_MASTERY_EXERCISES:
            for it in ctx.get(ex_key, []):
                raw = it.get("headword") or it.get("answer_headword") or it.get("word_lemma") or ""
                if normalize_lemma(raw) == norm_hw:
                    by_group.setdefault(exercise_group(ex_key), []).append((ex_key, it))
        return by_group

    def _word_card_id(self, hw):
        norm_hw = normalize_lemma(hw)
        return next(
            c["id"]
            for c in self.client.get("/api/cards").json()["cards"]
            if normalize_lemma(c["headword"]) == norm_hw
        )

    def _post_attempt(self, ex_key, it, hw, *, is_correct=True, **extra):
        payload = {
            "exercise_type": ex_key,
            "is_correct": is_correct,
            "word_lemma": hw,
            "item_key": it["item_key"],
            **extra,
        }
        res = self.client.post("/api/exercises/attempt", json=payload)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["item_state"]

    def _make_word_mastered_over_days(self, hw):
        """Проходить 4 кроки (DE→UA картка → Cloze → Конструктор → UA→DE картка) у різні календарні дні."""
        by_group = self._word_items_by_group(hw)
        card_id = self._word_card_id(hw)
        # День 1: картка DE→UA (група 1)
        r1 = self.client.post(f"/api/review/{card_id}", json={"rating": "good", "direction": "de_to_uk"})
        self.assertEqual(r1.status_code, 200, r1.text)
        self.assertEqual(r1.json()["mastery_stage"], 1)
        # Дні 2–3: вправи груп 2 (Cloze) і 3 (Конструктор)
        for group, expected_stage in ((2, 2), (3, 3)):
            with closing(database.get_connection()) as conn, conn:
                conn.execute(
                    "UPDATE review_state SET last_stage_advance_day = '2000-01-01' WHERE card_id = ?",
                    (card_id,),
                )
            ex_key, it = by_group[group][0]
            state = self._post_attempt(ex_key, it, hw)
            self.assertEqual(state["word_mastery_stage"], expected_stage)
        # День 4: активна картка UA→DE (група 4)
        with closing(database.get_connection()) as conn, conn:
            conn.execute(
                "UPDATE review_state SET last_stage_advance_day = '2000-01-01', due_at = '2000-01-02T00:00:00+00:00' WHERE card_id = ?",
                (card_id,),
            )
        r4 = self.client.post(f"/api/review/{card_id}", json={"rating": "good", "direction": "uk_to_de"})
        self.assertEqual(r4.status_code, 200, r4.text)
        self.assertEqual(r4.json()["mastery_stage"], 4)
        return card_id

    def test_zashkvar_prioritized_first_and_cleared_on_pass(self):
        self.client.post("/api/words/sync")
        ctx = self.client.get("/api/exercises/context?smart=true").json()
        cg_items = ctx["exercises"]["cloze_grammar"]
        self.assertGreaterEqual(len(cg_items), 3)
        target = cg_items[2]
        ikey = target["item_key"]

        # 1. Зашквар на 3-му завданні
        r1 = self.client.post(
            "/api/exercises/attempt",
            json={
                "exercise_type": "cloze_grammar",
                "is_correct": False,
                "word_lemma": target["headword"],
                "grammar_tag": target.get("grammar_tag", ""),
                "item_key": ikey,
                "revealed": False,
            },
        )
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.json()["item_state"]["status"], "failed")

        # 2. Наступний запит зі smart=true ставить САМЕ цей зашквар на перше місце!
        ctx2 = self.client.get("/api/exercises/context?smart=true").json()
        self.assertEqual(ctx2["exercises"]["cloze_grammar"][0]["item_key"], ikey)
        self.assertEqual(ctx2["exercises"]["cloze_grammar"][0]["progress"]["status"], "failed")
        self.assertEqual(ctx2["exercise_progress"]["cloze_grammar"]["failed"], 1)

        dash = self.client.get("/api/progress/dashboard").json()
        self.assertEqual(dash["zashkvar_count"], 1)
        self.assertEqual(dash["zashkvars"][0]["item_key"], ikey)

        # 3. Перездав правильно -> зашквар зникає
        r2 = self.client.post(
            "/api/exercises/attempt",
            json={
                "exercise_type": "cloze_grammar",
                "is_correct": True,
                "word_lemma": target["headword"],
                "grammar_tag": target.get("grammar_tag", ""),
                "item_key": ikey,
                "revealed": False,
            },
        )
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.json()["item_state"]["status"], "passed")

        dash2 = self.client.get("/api/progress/dashboard").json()
        self.assertEqual(dash2["zashkvar_count"], 0)

    def test_reveal_counts_as_zashkvar_not_passed(self):
        ctx = self.client.get("/api/exercises/context?smart=true").json()
        item = ctx["exercises"]["cloze_grammar"][0]
        res = self.client.post(
            "/api/exercises/attempt",
            json={
                "exercise_type": "cloze_grammar",
                "is_correct": False,
                "word_lemma": item["headword"],
                "item_key": item["item_key"],
                "revealed": True,
            },
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["item_state"]["status"], "failed")
        self.assertEqual(res.json()["item_state"]["needs_review"], 1)

    def test_same_screen_retry_keeps_error_until_next_clean_pass(self):
        item = self.client.get("/api/exercises/context?smart=true").json()["exercises"]["cloze_grammar"][0]
        ikey = item["item_key"]
        hw = item["headword"]

        err = self.client.post(
            "/api/exercises/attempt",
            json={"exercise_type": "cloze_grammar", "is_correct": False, "word_lemma": hw, "item_key": ikey, "log_error": True},
        ).json()["item_state"]
        self.assertEqual(err["status"], "failed")
        self.assertEqual(err["resolution_state"], "error_pending")
        self.assertEqual(err["needs_review"], 1)

        retry = self.client.post(
            "/api/exercises/attempt",
            json={
                "exercise_type": "cloze_grammar",
                "is_correct": True,
                "word_lemma": hw,
                "item_key": ikey,
                "log_error": True,
                "same_screen_retry": True,
            },
        ).json()["item_state"]
        self.assertEqual(retry["status"], "failed")
        self.assertEqual(retry["resolution_state"], "fixed_same_screen")
        self.assertEqual(retry["needs_review"], 1)
        radar = self.client.get("/api/radar").json()
        self.assertEqual(radar["total_attempts"], 1)
        self.assertEqual(radar["total_errors"], 1)
        self.assertEqual(self.client.get("/api/progress/dashboard").json()["zashkvar_count"], 1)

        clean = self.client.post(
            "/api/exercises/attempt",
            json={"exercise_type": "cloze_grammar", "is_correct": True, "word_lemma": hw, "item_key": ikey},
        ).json()["item_state"]
        self.assertEqual(clean["status"], "passed")
        self.assertEqual(clean["resolution_state"], "none")
        self.assertEqual(clean["needs_review"], 0)
        self.assertEqual(self.client.get("/api/progress/dashboard").json()["zashkvar_count"], 0)

    def test_used_hint_marks_hint_pending_without_error_or_debt(self):
        item = self.client.get("/api/exercises/context?smart=true").json()["exercises"]["cloze_grammar"][0]
        ikey = item["item_key"]
        hw = item["headword"]

        res = self.client.post(
            "/api/exercises/attempt",
            json={
                "exercise_type": "cloze_grammar",
                "is_correct": True,
                "word_lemma": hw,
                "item_key": ikey,
                "used_hint": True,
            },
        )
        self.assertEqual(res.status_code, 200)
        state = res.json()["item_state"]
        self.assertEqual(state["resolution_state"], "hint_pending")
        self.assertEqual(state["needs_review"], 0)
        self.assertEqual(state["status"], "hinted")
        radar = self.client.get("/api/radar").json()
        self.assertEqual(radar["total_attempts"], 0)
        self.assertEqual(self.client.get("/api/progress/dashboard").json()["zashkvar_count"], 0)
        # Слово не покарано: сходинка не знижена, а чистий повтор пізніше закриє hint_pending
        ctx = self.client.get("/api/exercises/context?smart=false").json()["exercises"]["cloze_grammar"]
        hinted_item = next(it for it in ctx if it["item_key"] == ikey)
        self.assertEqual(hinted_item["progress"]["status"], "hinted")

    def test_word_mastered_only_when_all_its_exercises_passed_without_zashkvar(self):
        self.client.post("/api/words/sync")
        cards = self.client.get("/api/cards").json()["cards"]
        hw = cards[0]["headword"]
        norm_hw = normalize_lemma(hw)
        card_id = self._word_card_id(hw)
        by_group = self._word_items_by_group(hw)
        self.assertTrue(all(group in by_group for group in (2, 3)))

        # День 1: перша чиста відповідь (картка DE→UA, група 1) піднімає лише на крок 1/4
        r1 = self.client.post(f"/api/review/{card_id}", json={"rating": "good", "direction": "de_to_uk"})
        self.assertEqual(r1.status_code, 200, r1.text)
        self.assertEqual(r1.json()["mastery_stage"], 1)
        self.assertIn("next_review_label", r1.json())
        # Навіть якщо того ж дня зробити складнішу вправу групи 3 — не більше +1 кроку за день
        ex3, it3 = by_group[3][0]
        state_same_day = self._post_attempt(ex3, it3, hw)
        self.assertEqual(state_same_day["word_mastery_stage"], 1)

        dash_mid = self.client.get("/api/progress/dashboard").json()
        wm_mid = next(w for w in dash_mid["word_mastery"] if w["lemma"] == norm_hw)
        self.assertEqual(wm_mid["stage"], "learning")
        self.assertEqual(wm_mid["mastery_stage"], 1)
        self.assertEqual(wm_mid["needs_refresh"], False)

        # Дні 2–3: по одному кроку за календарний день (групи 2 і 3)
        for group, expected_stage in ((2, 2), (3, 3)):
            with closing(database.get_connection()) as conn, conn:
                conn.execute(
                    "UPDATE review_state SET last_stage_advance_day = '2000-01-01' WHERE card_id = ?",
                    (card_id,),
                )
            ex_key, it = by_group[group][0]
            state = self._post_attempt(ex_key, it, hw)
            self.assertEqual(state["word_mastery_stage"], expected_stage)

        # День 4: активна картка UA→DE (група 4) переводить слово в mastered
        with closing(database.get_connection()) as conn, conn:
            conn.execute(
                "UPDATE review_state SET last_stage_advance_day = '2000-01-01', due_at = '2000-01-02T00:00:00+00:00' WHERE card_id = ?",
                (card_id,),
            )
        r4 = self.client.post(f"/api/review/{card_id}", json={"rating": "good", "direction": "uk_to_de"})
        self.assertEqual(r4.status_code, 200, r4.text)
        self.assertEqual(r4.json()["mastery_stage"], 4)

        sync_res = self.client.post("/api/words/sync")
        self.assertEqual(sync_res.status_code, 200)
        dash_done = self.client.get("/api/progress/dashboard").json()
        wm_done = next(w for w in dash_done["word_mastery"] if w["lemma"] == norm_hw)
        self.assertEqual(wm_done["stage"], "mastered")
        self.assertEqual(wm_done["mastery_stage"], 4)
        self.assertEqual(wm_done["needs_refresh"], False)
        self.assertEqual(wm_done["failed_items"], 0)

        w_rows = [w for w in self.client.get("/api/words").json()["words"] if w["lemma"] == norm_hw]
        self.assertTrue(w_rows)
        self.assertEqual(w_rows[0]["status"], "mastered")

        # Коли настав плановий повтор, mastered НЕ скидається в learning:
        # лише needs_refresh=True («✅ Знаю · час повторити»)
        with closing(database.get_connection()) as conn, conn:
            conn.execute(
                "UPDATE review_state SET due_at = ? WHERE card_id = ?",
                ((datetime.now(timezone.utc) - timedelta(days=1)).isoformat(), card_id),
            )
        dash_refresh = self.client.get("/api/progress/dashboard").json()
        wm_refresh = next(w for w in dash_refresh["word_mastery"] if w["lemma"] == norm_hw)
        self.assertEqual(wm_refresh["stage"], "mastered")
        self.assertTrue(wm_refresh["needs_refresh"])
        w_after = [w for w in self.client.get("/api/words").json()["words"] if w["lemma"] == norm_hw][0]
        self.assertEqual(w_after["status"], "mastered")
        self.assertTrue(w_after["exercise_mastery"]["needs_refresh"])

        # Помилка на mastered знижує рівно на 1 крок (4 → 3), а не обнуляє
        ex_fail, it_fail = by_group[3][1]
        self._post_attempt(ex_fail, it_fail, hw, is_correct=False)
        with closing(database.get_connection()) as conn:
            rs = conn.execute(
                "SELECT mastery_stage, due_at, recall_streak FROM review_state WHERE card_id = ?",
                (card_id,),
            ).fetchone()
        self.assertEqual(rs["mastery_stage"], 3)
        self.assertEqual(rs["recall_streak"], 0)
        w_after_err = [w for w in self.client.get("/api/words").json()["words"] if w["lemma"] == norm_hw][0]
        self.assertEqual(w_after_err["status"], "learning")

    def test_grammar_lab_zashkvar_smart_order_and_review_intervals(self):
        detail = self.client.get("/api/grammar/modules/strong_verbs?smart=true").json()
        sub = detail["sub_exercises"][1]
        self.assertGreaterEqual(len(sub["items"]), 3)
        target = sub["items"][2]
        ikey = target["item_key"]

        # Помилка на 3-му пункті Граматики
        self.client.post(
            "/api/exercises/attempt",
            json={
                "exercise_type": f"grammar:strong_verbs:{sub['slug']}",
                "is_correct": False,
                "module_slug": "strong_verbs",
                "grammar_tag": sub["title"],
                "item_key": ikey,
            },
        )
        detail2 = self.client.get("/api/grammar/modules/strong_verbs?smart=true").json()
        self.assertEqual(detail2["sub_exercises"][1]["items"][0]["item_key"], ikey)
        self.assertEqual(detail2["sub_exercises"][1]["failed_items"], 1)

        mods = self.client.get("/api/grammar/modules").json()["modules"]
        sv = next(m for m in mods if m["slug"] == "strong_verbs")
        self.assertEqual(sv["failed_items"], 1)

        # Review queue містить next_intervals для підписів на кнопках
        q = self.client.get("/api/review/queue").json()["queue"]
        self.assertTrue(q)
        self.assertEqual(q[0]["next_intervals"]["again"]["label"], "10 хв")
        self.assertEqual(q[0]["next_intervals"]["hard"]["label"], "1 день")
        self.assertEqual(q[0]["next_intervals"]["good"]["label"], "1 день")

        # Якщо картка мала далекий інтервал (14 дн.), зашквар у вправі підсуває її на завтра
        card_id = q[0]["card_id"]
        hw = q[0]["headword"]
        far_due = (datetime.now(timezone.utc) + timedelta(days=14)).isoformat()
        with closing(database.get_connection()) as conn, conn:
            conn.execute(
                "INSERT OR REPLACE INTO review_state (card_id, due_at, interval_minutes, recall_streak) VALUES (?, ?, ?, ?)",
                (card_id, far_due, 14 * 1440, 3),
            )
        self.client.post(
            "/api/exercises/attempt",
            json={"exercise_type": "cloze_grammar", "is_correct": False, "word_lemma": hw, "item_key": "wb:cloze_grammar:test_pull"},
        )
        with closing(database.get_connection()) as conn:
            row = conn.execute(
                "SELECT due_at, recall_streak, interval_minutes FROM review_state WHERE card_id = ?",
                (card_id,),
            ).fetchone()
        self.assertLess(row["due_at"], far_due)
        self.assertEqual(row["recall_streak"], 0)
        self.assertLessEqual(row["interval_minutes"], 1440)

    def test_retry_clears_zashkvar_without_double_error_log_and_sync_respects_zashkvar(self):
        self.client.post("/api/words/sync")
        item = self.client.get("/api/exercises/context?smart=true").json()["exercises"]["cloze_grammar"][0]
        ikey = item["item_key"]
        hw = item["headword"]

        # 1. Перша спроба (помилка) пишеться в error_log і ставить зашквар
        self.client.post(
            "/api/exercises/attempt",
            json={"exercise_type": "cloze_grammar", "is_correct": False, "word_lemma": hw, "item_key": ikey, "log_error": True},
        )
        # 2. Виправлення на тому ж екрані (log_error=False → same_screen) НЕ дублює error_log,
        #    ставить fixed_same_screen, але ТРИМАЄ борг needs_review=1 до наступного чистого підходу
        retry = self.client.post(
            "/api/exercises/attempt",
            json={"exercise_type": "cloze_grammar", "is_correct": True, "word_lemma": hw, "item_key": ikey, "log_error": False},
        ).json()["item_state"]
        self.assertEqual(retry["resolution_state"], "fixed_same_screen")
        self.assertEqual(retry["needs_review"], 1)
        radar = self.client.get("/api/radar").json()
        self.assertEqual(radar["total_attempts"], 1)
        self.assertEqual(radar["total_errors"], 1)
        dash = self.client.get("/api/progress/dashboard").json()
        self.assertEqual(dash["zashkvar_count"], 1)

        # Лише окремий чистий прохід (same_screen_retry=False) закриває борг
        clean = self.client.post(
            "/api/exercises/attempt",
            json={"exercise_type": "cloze_grammar", "is_correct": True, "word_lemma": hw, "item_key": ikey, "same_screen_retry": False},
        ).json()["item_state"]
        self.assertEqual(clean["needs_review"], 0)
        self.assertEqual(clean["resolution_state"], "none")
        self.assertEqual(clean["status"], "passed")
        dash = self.client.get("/api/progress/dashboard").json()
        self.assertEqual(dash["zashkvar_count"], 0)

        # 3. Зашквар на слові з recall_streak>=2 НЕ перетирається назад у mastered при sync
        card = self.client.get("/api/cards").json()["cards"][0]
        with closing(database.get_connection()) as conn, conn:
            conn.execute(
                "INSERT OR REPLACE INTO review_state (card_id, due_at, interval_minutes, recall_streak) VALUES (?, ?, ?, ?)",
                (card["id"], (datetime.now(timezone.utc) + timedelta(days=10)).isoformat(), 10 * 1440, 3),
            )
        self.client.post(
            "/api/exercises/attempt",
            json={"exercise_type": "cloze_grammar", "is_correct": False, "word_lemma": card["headword"], "item_key": ikey},
        )
        self.client.post("/api/words/sync")
        w_after = [w for w in self.client.get("/api/words").json()["words"] if w["lemma"] == normalize_lemma(card["headword"])][0]
        self.assertEqual(w_after["status"], "learning")

    def test_live_phrase_no_vocab_pollution_due_priority_search_and_auto_reset(self):
        from backend import tts_service

        # 1. Довга «Фраза з життя» без focus_word не потрапляє у таблицю words як фейкова лема
        long_de = "Das ist eine wirklich lange Alltagsphrase ohne Fokuswort."
        self.client.post(
            "/api/live-phrase",
            json={"de": long_de, "uk": "Це справді довга фраза.", "generate_tts": False},
        )
        words_after = self.client.get("/api/words").json()["words"]
        self.assertFalse(any("wirklich lange" in w["lemma"].lower() for w in words_after))

        # 2. Пошук карток працює і по тексту речень
        found_cards = self.client.get("/api/cards?search=Alltagsphrase").json()["cards"]
        self.assertTrue(found_cards)

        # 3. Статус "auto" скидає status_manual назад на 0
        wid = words_after[0]["id"]
        self.assertEqual(self.client.patch(f"/api/words/{wid}", json={"status": "mastered"}).status_code, 200)
        w_man = [w for w in self.client.get("/api/words").json()["words"] if w["id"] == wid][0]
        self.assertEqual(w_man["status_manual"], 1)
        self.assertEqual(self.client.patch(f"/api/words/{wid}", json={"status": "auto"}).status_code, 200)
        w_auto = [w for w in self.client.get("/api/words").json()["words"] if w["id"] == wid][0]
        self.assertEqual(w_auto["status_manual"], 0)

        # 4. Стабільний ключ граматики (не числовий індекс) + пріоритет due перед new
        detail = self.client.get("/api/grammar/modules/strong_verbs?smart=true").json()
        it0 = detail["sub_exercises"][1]["items"][2]
        self.assertFalse(it0["item_key"].rsplit(":", 1)[-1].isdigit())

        past_due = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(timespec="seconds")
        with closing(database.get_connection()) as conn, conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO item_progress (
                    item_key, exercise_type, module_slug, word_lemma, grammar_tag,
                    attempts, correct_count, fail_count, streak, needs_review, last_seen_at, next_due_at
                ) VALUES (?, 'grammar:strong_verbs:test', 'strong_verbs', '', '', 1, 1, 0, 1, 0, ?, ?)
                """,
                (it0["item_key"], past_due, past_due),
            )
        detail2 = self.client.get("/api/grammar/modules/strong_verbs?smart=true").json()
        self.assertEqual(detail2["sub_exercises"][1]["items"][0]["item_key"], it0["item_key"])
        self.assertEqual(detail2["sub_exercises"][1]["items"][0]["progress"]["status"], "due")

        # 5. Cleanup orphan MP3 endpoint
        tts_service.AUDIO_DIR.mkdir(parents=True, exist_ok=True)
        orphan = tts_service.AUDIO_DIR / "orphan_test_file.mp3"
        orphan.write_bytes(b"0" * 512)
        res = self.client.post("/api/audio/cleanup")
        self.assertEqual(res.status_code, 200)
        self.assertGreaterEqual(res.json()["removed_files"], 1)
        self.assertFalse(orphan.exists())

        # 6. export-vocab --all бачить увесь чистий словник words (688+)
        vocab_all = database.get_known_vocabulary(reviewed_only=False)
        self.assertGreaterEqual(len(vocab_all), 650)

    def test_v051_review_fixes_vanishing_migration_auto_focus_word_and_radar_labels(self):
        from backend.exercise_engine import migrate_legacy_grammar_keys

        # 1. Видалені self-rating вправи виключені з WORD_MASTERY_EXERCISES, а order_full входить
        for retired in ("vanishing", "skeleton", "audio_zoom"):
            self.assertNotIn(retired, WORD_MASTERY_EXERCISES)
        self.assertIn("order_full", WORD_MASTERY_EXERCISES)
        self.client.post("/api/words/sync")
        card = self.client.get("/api/cards").json()["cards"][0]
        ord_item = next(
            it for it in self.client.get("/api/exercises/context?smart=false").json()["exercises"]["order_full"]
            if it["headword"] == card["headword"]
        )
        self.client.post(
            "/api/exercises/attempt",
            json={"exercise_type": "order_full", "is_correct": False, "word_lemma": card["headword"], "item_key": ord_item["item_key"]},
        )
        w_row = [w for w in self.client.get("/api/words").json()["words"] if w["lemma"] == normalize_lemma(card["headword"])][0]
        self.assertEqual(w_row["status"], "learning")

        # 2. Міграція старих індексних ключів граматики у стабільні sha1-ключі
        detail = self.client.get("/api/grammar/modules/strong_verbs?smart=false").json()
        expected_key = detail["sub_exercises"][1]["items"][1]["item_key"]
        with closing(database.get_connection()) as conn, conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO item_progress (
                    item_key, exercise_type, module_slug, word_lemma, grammar_tag,
                    attempts, correct_count, fail_count, streak, needs_review, last_seen_at, next_due_at
                ) VALUES ('grammar:strong_verbs:vowel_shift:1', 'grammar:strong_verbs:vowel_shift', 'strong_verbs', '', '', 2, 1, 1, 1, 0, '2026-01-01T00:00:00+00:00', '2026-01-04T00:00:00+00:00')
                """
            )
        mig = migrate_legacy_grammar_keys()
        self.assertGreaterEqual(mig["migrated"], 1)
        with closing(database.get_connection()) as conn:
            old_exists = conn.execute(
                "SELECT 1 FROM item_progress WHERE item_key = 'grammar:strong_verbs:vowel_shift:1'"
            ).fetchone()
            new_exists = conn.execute(
                "SELECT 1 FROM item_progress WHERE item_key = ?", (expected_key,)
            ).fetchone()
        self.assertIsNone(old_exists)
        self.assertIsNotNone(new_exists)

        # 3. Короткі «Фрази з життя» без focus_word НЕ потрапляють у words та /api/vocab,
        #    а коректний focus_word з 3 слів — ПОТРАПЛЯЄ
        self.client.post(
            "/api/live-phrase",
            json={"de": "Bis bald!", "uk": "До скорої зустрічі!", "generate_tts": False},
        )
        self.client.post(
            "/api/live-phrase",
            json={"de": "Ich spreche am Telefon.", "uk": "Я говорю по телефону.", "focus_word": "am Telefon sprechen", "generate_tts": False},
        )
        words_lemmas = {w["lemma"].lower() for w in self.client.get("/api/words").json()["words"]}
        vocab_hws = {v["headword"].lower() for v in self.client.get("/api/vocab").json()["vocab"]}
        self.assertNotIn("bis bald!", words_lemmas)
        self.assertNotIn("bis bald!", vocab_hws)
        self.assertIn("am telefon sprechen", words_lemmas)

        # 4. Скидання ручного mastered -> auto одразу перераховує статус на learning
        wid = [w["id"] for w in self.client.get("/api/words").json()["words"] if w["lemma"] == normalize_lemma(card["headword"])][0]
        self.client.patch(f"/api/words/{wid}", json={"status": "mastered"})
        self.client.patch(f"/api/words/{wid}", json={"status": "auto"})
        w_after_auto = [w for w in self.client.get("/api/words").json()["words"] if w["id"] == wid][0]
        self.assertEqual(w_after_auto["status_manual"], 0)
        self.assertEqual(w_after_auto["status"], "learning")

        # 5. /api/radar повертає людську українську назву label для grammar:*
        self.client.post(
            "/api/exercises/attempt",
            json={"exercise_type": "grammar:strong_verbs:vowel_shift", "is_correct": False, "module_slug": "strong_verbs"},
        )
        radar = self.client.get("/api/radar").json()
        gram_row = next(r for r in radar["by_exercise"] if r["exercise_type"] == "grammar:strong_verbs:vowel_shift")
        self.assertIn("Сильні та неправильні дієслова", gram_row["label"])

    def test_v052_single_source_mastered_explicit_ids_reviewed_only_and_audio_cache_gc(self):
        import hashlib
        from backend import tts_service
        from backend.exercise_engine import migrate_legacy_grammar_keys
        from backend.grammar_catalog import GRAMMAR_LABS

        self.client.post("/api/words/sync")
        card = self.client.get("/api/cards").json()["cards"][0]
        hw = card["headword"]
        norm_hw = normalize_lemma(hw)

        # 1. 4 кроки по різних днях -> mastered ПЕРЕЖИВАЄ sync та status="auto"
        self._make_word_mastered_over_days(hw)
        self.client.post("/api/words/sync")
        w_after_sync = [w for w in self.client.get("/api/words").json()["words"] if w["lemma"] == norm_hw][0]
        self.assertEqual(w_after_sync["status"], "mastered")

        self.client.patch(f"/api/words/{w_after_sync['id']}", json={"status": "auto"})
        w_after_auto = [w for w in self.client.get("/api/words").json()["words"] if w["id"] == w_after_sync["id"]][0]
        self.assertEqual(w_after_auto["status"], "mastered")

        # 2. reviewed_only=True тепер включає words зі статусом mastered (і промпт-білдер його бачить)
        known = database.get_known_vocabulary(reviewed_only=True)
        self.assertTrue(any(normalize_lemma(k["headword"]) == norm_hw for k in known))

        # 3. Усі 129 граматичних пунктів мають явний унікальний id + hash->id міграція + захист від 10-цифрового хешу
        all_ids = [
            it["id"]
            for m in GRAMMAR_LABS.values()
            for s in m["sub_exercises"]
            for it in s["items"]
        ]
        self.assertEqual(len(all_ids), 129)
        self.assertEqual(len(set(all_ids)), 129)

        sample_item = GRAMMAR_LABS["strong_verbs"]["sub_exercises"][1]["items"][1]
        old_hash = hashlib.sha1(sample_item["prompt"].strip().encode("utf-8")).hexdigest()[:10]
        old_hash_key = f"grammar:strong_verbs:vowel_shift:{old_hash}"
        explicit_key = f"grammar:strong_verbs:vowel_shift:{sample_item['id']}"
        all_digit_hash_key = "grammar:strong_verbs:vowel_shift:1234567890"
        with closing(database.get_connection()) as conn, conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO item_progress (
                    item_key, exercise_type, module_slug, word_lemma, grammar_tag,
                    attempts, correct_count, fail_count, streak, needs_review, last_seen_at, next_due_at
                ) VALUES (?, 'grammar:strong_verbs:vowel_shift', 'strong_verbs', '', '', 2, 1, 1, 1, 0, '2026-01-01T00:00:00+00:00', '2026-01-04T00:00:00+00:00')
                """,
                (old_hash_key,),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO item_progress (
                    item_key, exercise_type, module_slug, word_lemma, grammar_tag,
                    attempts, correct_count, fail_count, streak, needs_review, last_seen_at, next_due_at
                ) VALUES (?, 'grammar:strong_verbs:vowel_shift', 'strong_verbs', '', '', 1, 1, 0, 1, 0, '2026-01-01T00:00:00+00:00', '2026-01-04T00:00:00+00:00')
                """,
                (all_digit_hash_key,),
            )
        migrate_legacy_grammar_keys()
        with closing(database.get_connection()) as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM item_progress WHERE item_key = ?", (old_hash_key,)).fetchone())
            self.assertIsNotNone(conn.execute("SELECT 1 FROM item_progress WHERE item_key = ?", (explicit_key,)).fetchone())
            # 10-цифровий ключ НЕ сприйнято як старий індекс і НЕ видалено
            self.assertIsNotNone(conn.execute("SELECT 1 FROM item_progress WHERE item_key = ?", (all_digit_hash_key,)).fetchone())

        # 4. cleanup_orphan_audio_files чистить і старі audio_cache-записи, не прив'язані до sentences
        tts_service.AUDIO_DIR.mkdir(parents=True, exist_ok=True)
        stale_mp3 = tts_service.AUDIO_DIR / "stale_cached_sent.mp3"
        stale_mp3.write_bytes(b"1" * 512)
        with closing(database.get_connection()) as conn, conn:
            conn.execute(
                "INSERT OR REPLACE INTO audio_cache (cache_key, text, lang, voice, rate, url, created_at) VALUES (?, 'old', 'de', 'v', '+0%', '/audio/stale_cached_sent.mp3', '2026-01-01')",
                ("stale_cached_sent",),
            )
        gc_res = self.client.post("/api/audio/cleanup").json()
        self.assertGreaterEqual(gc_res["removed_files"], 1)
        self.assertGreaterEqual(gc_res["removed_cache_rows"], 1)
        self.assertFalse(stale_mp3.exists())
        with closing(database.get_connection()) as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM audio_cache WHERE cache_key = 'stale_cached_sent'").fetchone())

    def test_removed_exercise_ratings_filtered_in_api_export_and_import(self):
        database.set_exercise_rating("cloze_grammar", "like")
        with closing(database.get_connection()) as conn, conn:
            conn.execute(
                "INSERT OR REPLACE INTO exercise_ratings (exercise_key, rating, updated_at) VALUES ('skeleton', 'drop', '2026-01-01T00:00:00+00:00')"
            )
        ratings = self.client.get("/api/exercise-ratings").json()["ratings"]
        self.assertIn("cloze_grammar", ratings)
        self.assertNotIn("skeleton", ratings)

        exported = self.client.get("/api/progress/export").json()
        exported_keys = {r["exercise_key"] for r in exported["exercise_ratings"]}
        self.assertIn("cloze_grammar", exported_keys)
        self.assertNotIn("skeleton", exported_keys)

        # Імпорт старого бекапу з видаленими ключами ігнорує їх
        exported["exercise_ratings"].append(
            {"exercise_key": "vanishing", "rating": "drop", "updated_at": "2026-01-01T00:00:00+00:00"}
        )
        imp = self.client.post("/api/progress/import", json=exported)
        self.assertEqual(imp.status_code, 200, imp.text)
        ratings_after = self.client.get("/api/exercise-ratings").json()["ratings"]
        self.assertIn("cloze_grammar", ratings_after)
        self.assertNotIn("vanishing", ratings_after)
