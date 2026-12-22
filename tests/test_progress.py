from datetime import datetime, timedelta, timezone
from contextlib import closing

from backend import database
from backend.exercise_engine import WORD_MASTERY_EXERCISES
from backend.vocab_parser import normalize_lemma
from test_import import LibraryTestCase


class ProgressAndZashkvarTests(LibraryTestCase):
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

    def test_word_mastered_only_when_all_its_exercises_passed_without_zashkvar(self):
        self.client.post("/api/words/sync")
        ctx = self.client.get("/api/exercises/context?smart=false").json()["exercises"]

        # Збираємо всі перевірювані вправи для першої активної картки (der Schlüssel)
        cards = self.client.get("/api/cards").json()["cards"]
        hw = cards[0]["headword"]
        norm_hw = normalize_lemma(hw)

        word_items = []
        for ex_key in WORD_MASTERY_EXERCISES:
            for it in ctx.get(ex_key, []):
                raw = it.get("headword") or it.get("answer_headword") or it.get("word_lemma") or ""
                if normalize_lemma(raw) == norm_hw:
                    word_items.append((ex_key, it))
        self.assertGreaterEqual(len(word_items), 3)

        # Проходимо всі, крім останнього
        for ex_key, it in word_items[:-1]:
            self.client.post(
                "/api/exercises/attempt",
                json={"exercise_type": ex_key, "is_correct": True, "word_lemma": hw, "item_key": it["item_key"]},
            )
        dash_mid = self.client.get("/api/progress/dashboard").json()
        wm_mid = next(w for w in dash_mid["word_mastery"] if w["lemma"] == norm_hw)
        self.assertEqual(wm_mid["stage"], "learning")
        self.assertEqual(wm_mid["passed_items"], len(word_items) - 1)

        # Зашквар на останньому завданні -> статус zashkvar і first_fail вказує на нього
        last_ex, last_it = word_items[-1]
        self.client.post(
            "/api/exercises/attempt",
            json={"exercise_type": last_ex, "is_correct": False, "word_lemma": hw, "item_key": last_it["item_key"]},
        )
        dash_fail = self.client.get("/api/progress/dashboard").json()
        wm_fail = next(w for w in dash_fail["word_mastery"] if w["lemma"] == norm_hw)
        self.assertEqual(wm_fail["stage"], "zashkvar")
        self.assertEqual(wm_fail["first_fail"]["item_key"], last_it["item_key"])

        # Перездаємо останнє завдання правильно -> слово стає mastered (і в words теж!)
        self.client.post(
            "/api/exercises/attempt",
            json={"exercise_type": last_ex, "is_correct": True, "word_lemma": hw, "item_key": last_it["item_key"]},
        )
        dash_done = self.client.get("/api/progress/dashboard").json()
        wm_done = next(w for w in dash_done["word_mastery"] if w["lemma"] == norm_hw)
        self.assertEqual(wm_done["stage"], "mastered")
        self.assertEqual(wm_done["passed_items"], len(word_items))
        self.assertEqual(wm_done["failed_items"], 0)

        w_rows = [w for w in self.client.get("/api/words").json()["words"] if w["lemma"] == norm_hw]
        self.assertTrue(w_rows)
        self.assertEqual(w_rows[0]["status"], "mastered")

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
        self.assertEqual(q[0]["next_intervals"]["good"]["label"], "3 дні")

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
            new_due = conn.execute("SELECT due_at FROM review_state WHERE card_id = ?", (card_id,)).fetchone()["due_at"]
        self.assertLess(new_due, far_due)
