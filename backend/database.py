import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Dict, Any, Optional

from backend.pack import Pack
from backend.storage import BASE_DIR, DATA_DIR, DEMO_DIR, prepare_storage
from backend.srs import (
    DAY_MINUTES,
    STANDALONE_EXERCISES,
    direction_group,
    exercise_group,
    learning_day_str,
    next_review_label,
    step_after_success,
    step_back_on_error,
)
from backend.vocab_parser import (
    clean_spoken_lemma,
    load_default_vocab_file,
    normalize_lemma,
    classify_entry,
)

DB_PATH = DATA_DIR / "du_learning.db"

GRAMMAR_MODULES_SEED = [
    ("strong_verbs", "1. Сильні та неправильні дієслова", "4 форми (Infinitiv · du/er · Präteritum · Perfekt)", "🔥", 1),
    ("modals", "2. Модальні дієслова", "Значення, рамка, Präteritum, nicht dürfen vs nicht müssen", "⚡", 2),
    ("rektion", "3. Дієслова з прийменниками (Rektion)", "denken an + Akk, warten auf + Akk, + Dativ, Worauf/Auf wen", "🧲", 3),
    ("questions", "4. Питальні слова та питання", "W-Fragen, Ja/Nein, Wo/Wohin/Woher, Wer/Wen/Wem, непрямі питання", "❓", 4),
    ("connectors", "5. Слова-зв'язки (Konnektoren)", "da, weil, danach, obwohl, deshalb, trotzdem, denn — 3 порядки слів", "🔗", 5),
    ("articles", "6. Артиклі, рід і відмінки", "der/die/das у Nom/Akk/Dat/Gen, пастка die→der у Dativ, прикметники", "🎯", 6),
    ("wechsel", "7. Wechselpräpositionen (Wo? vs Wohin?)", "liegen/legen, stehen/stellen, in die vs in den, локації", "🧭", 7),
    ("prefixes", "8. Префікси дієслів (Trennbar / Untrennbar)", "auf-/zu-/an-/ausmachen, де ge- у Perfekt, злипання у підрядному", "🧩", 8),
    ("reflexive", "9. Зворотні дієслова (sich)", "mich/dich/sich/uns/euch, позиція sich, Akkusativ vs Dativ (mir)", "🔄", 9),
    ("pronouns", "10. Особові, присвійні та зворотні займенники", "ich/mich/mir, mein/meinen/meinem, sich/mich/mir у контексті", "👥", 10),
]

_INITIALIZED_DB_PATHS: set[str] = set()
REMOVED_EXERCISE_TYPES = ("triple_context", "mini_dialogue", "story_pack", "vanishing", "skeleton", "audio_zoom")


def get_connection() -> sqlite3.Connection:
    prepare_storage()
    conn = sqlite3.connect(str(DB_PATH), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db() -> None:
    db_key = str(Path(DB_PATH).resolve())
    if db_key in _INITIALIZED_DB_PATHS and Path(DB_PATH).exists():
        return
    conn = get_connection()
    with conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS packs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pack_title TEXT NOT NULL,
                category TEXT NOT NULL,
                pack_type TEXT NOT NULL DEFAULT 'word_list',
                description TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS cards (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pack_id INTEGER,
                headword TEXT NOT NULL,
                translation TEXT NOT NULL,
                category TEXT NOT NULL,
                pack_type TEXT NOT NULL DEFAULT 'word_list',
                part_of_speech TEXT DEFAULT '',
                gender TEXT DEFAULT '',
                plural TEXT DEFAULT '',
                forms_summary TEXT DEFAULT '',
                mastery_level INTEGER DEFAULT 0,
                is_favorite INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (pack_id) REFERENCES packs(id) ON DELETE SET NULL,
                UNIQUE(headword, category)
            );

            CREATE TABLE IF NOT EXISTS sentences (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                card_id INTEGER NOT NULL,
                level TEXT NOT NULL,
                de TEXT NOT NULL,
                uk TEXT NOT NULL,
                source TEXT DEFAULT 'Створено для навчання',
                grammar_tags_json TEXT DEFAULT '[]',
                complexity_notes_json TEXT DEFAULT '[]',
                tokens_json TEXT DEFAULT '[]',
                audio_de_normal TEXT DEFAULT '',
                audio_de_slow TEXT DEFAULT '',
                audio_uk TEXT DEFAULT '',
                uk_source TEXT NOT NULL DEFAULT 'manual',
                sort_order INTEGER DEFAULT 0,
                FOREIGN KEY (card_id) REFERENCES cards(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS word_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                words_or_topic TEXT NOT NULL,
                mode TEXT NOT NULL DEFAULT 'word_list',
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS review_state (
                card_id INTEGER PRIMARY KEY REFERENCES cards(id) ON DELETE CASCADE,
                due_at TEXT NOT NULL,
                interval_minutes INTEGER NOT NULL,
                recall_streak INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS review_history (
                id INTEGER PRIMARY KEY,
                card_id INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
                rating TEXT NOT NULL CHECK (rating IN ('again', 'hard', 'good')),
                reviewed_at TEXT NOT NULL,
                due_at TEXT NOT NULL
            );

            -- 4-шарова розширена архітектура (v0.3.0)
            CREATE TABLE IF NOT EXISTS words (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lemma TEXT NOT NULL UNIQUE,
                display_headword TEXT NOT NULL,
                spoken_lemma TEXT NOT NULL,
                translation TEXT NOT NULL,
                pos TEXT NOT NULL DEFAULT 'noun',
                gender TEXT DEFAULT '',
                plural TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'backlog',
                lesson_date TEXT DEFAULT '',
                source_list TEXT NOT NULL DEFAULT 'main_vocab',
                morphology_json TEXT NOT NULL DEFAULT '{}',
                popup_json TEXT NOT NULL DEFAULT '{}',
                is_favorite INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS grammar_modules (
                slug TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                subtitle TEXT DEFAULT '',
                icon TEXT DEFAULT '📚',
                sort_order INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS word_modules (
                word_id INTEGER NOT NULL REFERENCES words(id) ON DELETE CASCADE,
                module_slug TEXT NOT NULL REFERENCES grammar_modules(slug) ON DELETE CASCADE,
                PRIMARY KEY (word_id, module_slug)
            );

            CREATE TABLE IF NOT EXISTS sentence_words (
                sentence_id INTEGER NOT NULL REFERENCES sentences(id) ON DELETE CASCADE,
                word_id INTEGER NOT NULL REFERENCES words(id) ON DELETE CASCADE,
                role TEXT NOT NULL DEFAULT 'cross',
                PRIMARY KEY (sentence_id, word_id)
            );

            CREATE TABLE IF NOT EXISTS stories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                story_key TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL,
                level TEXT NOT NULL DEFAULT 'A2–B1',
                de_text TEXT NOT NULL,
                uk_text TEXT NOT NULL,
                words_used_json TEXT NOT NULL DEFAULT '[]',
                sentences_json TEXT NOT NULL DEFAULT '[]',
                gaps_json TEXT NOT NULL DEFAULT '[]',
                audio_de_normal TEXT DEFAULT '',
                audio_de_slow TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS exercise_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_key TEXT NOT NULL UNIQUE,
                module_slug TEXT DEFAULT '',
                exercise_slug TEXT NOT NULL,
                level TEXT DEFAULT 'середнє',
                prompt_text TEXT NOT NULL,
                uk_hint TEXT DEFAULT '',
                target_de TEXT DEFAULT '',
                payload_json TEXT NOT NULL DEFAULT '{}',
                explanation TEXT DEFAULT '',
                audio_prompt TEXT DEFAULT '',
                audio_target TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS audio_cache (
                cache_key TEXT PRIMARY KEY,
                text TEXT NOT NULL,
                lang TEXT NOT NULL DEFAULT 'de',
                voice TEXT NOT NULL,
                rate TEXT NOT NULL,
                url TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS error_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                exercise_type TEXT NOT NULL,
                module_slug TEXT DEFAULT '',
                word_lemma TEXT DEFAULT '',
                grammar_tag TEXT DEFAULT '',
                is_correct INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS item_progress (
                item_key TEXT PRIMARY KEY,
                exercise_type TEXT NOT NULL,
                module_slug TEXT DEFAULT '',
                word_lemma TEXT DEFAULT '',
                grammar_tag TEXT DEFAULT '',
                attempts INTEGER NOT NULL DEFAULT 0,
                correct_count INTEGER NOT NULL DEFAULT 0,
                fail_count INTEGER NOT NULL DEFAULT 0,
                streak INTEGER NOT NULL DEFAULT 0,
                needs_review INTEGER NOT NULL DEFAULT 0,
                last_seen_at TEXT NOT NULL,
                next_due_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS exercise_ratings (
                exercise_key TEXT PRIMARY KEY,
                rating TEXT NOT NULL CHECK (rating IN ('like', 'meh', 'drop')),
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_sentences_card_id ON sentences(card_id);
            CREATE INDEX IF NOT EXISTS idx_sentence_words_word_id ON sentence_words(word_id);
            CREATE INDEX IF NOT EXISTS idx_word_modules_slug ON word_modules(module_slug);
            CREATE INDEX IF NOT EXISTS idx_review_history_card_id ON review_history(card_id);
            CREATE INDEX IF NOT EXISTS idx_error_log_type_tag ON error_log(exercise_type, grammar_tag);
            CREATE INDEX IF NOT EXISTS idx_item_progress_due ON item_progress(needs_review, next_due_at);
            CREATE INDEX IF NOT EXISTS idx_item_progress_mod ON item_progress(module_slug, needs_review);
            CREATE INDEX IF NOT EXISTS idx_item_progress_word ON item_progress(word_lemma, needs_review);
            """
        )
        # Легка міграція для збереження ручного статусу слова та прапорця focus_word у картках
        word_cols = {r["name"] for r in conn.execute("PRAGMA table_info(words)").fetchall()}
        if "status_manual" not in word_cols:
            conn.execute("ALTER TABLE words ADD COLUMN status_manual INTEGER NOT NULL DEFAULT 0")
        card_cols = {r["name"] for r in conn.execute("PRAGMA table_info(cards)").fetchall()}
        if "has_focus_word" not in card_cols:
            conn.execute("ALTER TABLE cards ADD COLUMN has_focus_word INTEGER NOT NULL DEFAULT 1")
            # Backfill: старі «Фрази з життя» без фокусного слова (де headword = обрізане або повне речення)
            legacy_phrases = conn.execute(
                """
                SELECT c.id, c.headword, s.de
                FROM cards AS c
                JOIN sentences AS s ON s.card_id = c.id
                WHERE c.category = '⚡ Фрази з життя' AND c.part_of_speech = 'phrase'
                """
            ).fetchall()
            for lp in legacy_phrases:
                de_s = (lp["de"] or "").strip()
                hw_s = (lp["headword"] or "").strip()
                auto_hw = de_s[:38] + ("…" if len(de_s) > 38 else "")
                if hw_s == auto_hw or hw_s == de_s:
                    conn.execute("UPDATE cards SET has_focus_word = 0 WHERE id = ?", (lp["id"],))

        # Міграції v0.6.0: єдиний 4-кроковий стан слова на базі review_state + resolution_state
        rs_cols = {r["name"] for r in conn.execute("PRAGMA table_info(review_state)").fetchall()}
        rs_just_migrated = "mastery_stage" not in rs_cols
        if rs_just_migrated:
            conn.execute("ALTER TABLE review_state ADD COLUMN mastery_stage INTEGER NOT NULL DEFAULT 0")
        if "last_stage_advance_day" not in rs_cols:
            conn.execute("ALTER TABLE review_state ADD COLUMN last_stage_advance_day TEXT NOT NULL DEFAULT ''")
        if "preferred_direction" not in rs_cols:
            conn.execute(
                "ALTER TABLE review_state ADD COLUMN preferred_direction TEXT NOT NULL DEFAULT 'de_to_uk'"
            )
        sent_cols = {r["name"] for r in conn.execute("PRAGMA table_info(sentences)").fetchall()}
        if "uk_source" not in sent_cols:
            conn.execute(
                "ALTER TABLE sentences ADD COLUMN uk_source TEXT NOT NULL DEFAULT 'manual'"
            )
        ip_cols = {r["name"] for r in conn.execute("PRAGMA table_info(item_progress)").fetchall()}
        if "resolution_state" not in ip_cols:
            conn.execute(
                "ALTER TABLE item_progress ADD COLUMN resolution_state TEXT NOT NULL DEFAULT 'none'"
            )
            conn.execute(
                "UPDATE item_progress SET resolution_state = 'error_pending' WHERE needs_review = 1"
            )
        # Прибираємо застарілі борги, оцінки й логи вимкнених вправ (v0.6.3 / v0.6.8 / v0.6.10)
        placeholders_rm = ",".join("?" for _ in REMOVED_EXERCISE_TYPES)
        conn.execute(
            f"DELETE FROM item_progress WHERE exercise_type IN ({placeholders_rm})",
            REMOVED_EXERCISE_TYPES,
        )
        conn.execute(
            f"DELETE FROM exercise_ratings WHERE exercise_key IN ({placeholders_rm})",
            REMOVED_EXERCISE_TYPES,
        )
        conn.execute(
            f"DELETE FROM error_log WHERE exercise_type IN ({placeholders_rm})",
            REMOVED_EXERCISE_TYPES,
        )
        if rs_just_migrated:
            for r in conn.execute("SELECT card_id, recall_streak FROM review_state").fetchall():
                crow = conn.execute("SELECT headword FROM cards WHERE id = ?", (r["card_id"],)).fetchone()
                if not crow:
                    continue
                lemma = normalize_lemma(crow["headword"])
                wrow = conn.execute(
                    "SELECT status, status_manual FROM words WHERE lemma = ?", (lemma,)
                ).fetchone()
                has_error = (
                    conn.execute(
                        "SELECT 1 FROM item_progress WHERE word_lemma = ? AND needs_review = 1 LIMIT 1",
                        (lemma,),
                    ).fetchone()
                    is not None
                )
                if has_error:
                    stage = 1
                elif wrow and wrow["status"] == "mastered" and not wrow["status_manual"]:
                    stage = 4
                else:
                    stage = min(4, max(1, int(r["recall_streak"] or 0) + 1))
                conn.execute(
                    "UPDATE review_state SET mastery_stage = ? WHERE card_id = ?",
                    (stage, r["card_id"]),
                )

        for slug, title, subtitle, icon, order in GRAMMAR_MODULES_SEED:
            conn.execute(
                """
                INSERT INTO grammar_modules (slug, title, subtitle, icon, sort_order)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(slug) DO UPDATE SET
                    title = excluded.title,
                    subtitle = excluded.subtitle,
                    icon = excluded.icon,
                    sort_order = excluded.sort_order
                """,
                (slug, title, subtitle, icon, order),
            )
    conn.close()
    _INITIALIZED_DB_PATHS.add(db_key)


def sync_master_vocabulary() -> dict[str, int]:
    """
    Синхронізує повний словник користувача (user_vocabulary_full.txt + додаткові списки),
    наявні картки (cards), канонічні попапи та перехресні зв'язки sentence_words.
    Не змінює рядки у packs / cards / sentences.
    """
    init_db()
    now = datetime.now().isoformat(timespec="seconds")
    vocab_sources = [
        (DEMO_DIR / "user_vocabulary_full.txt", "main_vocab"),
        (DEMO_DIR / "vocab" / "strong_verbs.txt", "strong_verbs"),
        (DEMO_DIR / "vocab" / "preposition_verbs.txt", "preposition_verbs"),
        (DEMO_DIR / "vocab" / "connectors.txt", "connectors"),
        (DEMO_DIR / "vocab" / "questions.txt", "questions"),
        (DEMO_DIR / "vocab" / "pronouns.txt", "pronouns"),
    ]
    specialized_sources = ("strong_verbs", "preposition_verbs", "connectors", "questions", "pronouns")

    added = 0
    valid_lemmas: set[str] = set()
    with closing(get_connection()) as conn, conn:
        for path, source_name in vocab_sources:
            for item in load_default_vocab_file(path):
                valid_lemmas.add(item["lemma"])
                popup_str = json.dumps(item.get("popup", {}), ensure_ascii=False)
                cur = conn.execute(
                    """
                    INSERT INTO words (
                        lemma, display_headword, spoken_lemma, translation,
                        pos, gender, plural, status, lesson_date, source_list,
                        morphology_json, popup_json, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'backlog', ?, ?, ?, ?, ?)
                    ON CONFLICT(lemma) DO UPDATE SET
                        display_headword = CASE
                            WHEN excluded.source_list IN ('strong_verbs', 'preposition_verbs', 'connectors', 'questions', 'pronouns') THEN excluded.display_headword
                            WHEN words.source_list = 'main_vocab' THEN excluded.display_headword
                            ELSE words.display_headword
                        END,
                        spoken_lemma = CASE
                            WHEN excluded.source_list IN ('strong_verbs', 'preposition_verbs', 'connectors', 'questions', 'pronouns') THEN excluded.spoken_lemma
                            ELSE words.spoken_lemma
                        END,
                        pos = CASE
                            WHEN excluded.source_list IN ('strong_verbs', 'preposition_verbs', 'connectors', 'questions', 'pronouns') THEN excluded.pos
                            WHEN words.source_list = 'main_vocab' THEN excluded.pos
                            ELSE words.pos
                        END,
                        gender = CASE WHEN excluded.gender != '' THEN excluded.gender ELSE words.gender END,
                        lesson_date = CASE WHEN words.lesson_date = '' THEN excluded.lesson_date ELSE words.lesson_date END,
                        plural = CASE WHEN words.plural = '' THEN excluded.plural ELSE words.plural END,
                        morphology_json = CASE
                            WHEN excluded.source_list IN ('strong_verbs', 'preposition_verbs', 'connectors', 'questions', 'pronouns') THEN excluded.morphology_json
                            WHEN words.source_list = 'main_vocab' THEN excluded.morphology_json
                            ELSE words.morphology_json
                        END,
                        popup_json = CASE
                            WHEN excluded.source_list IN ('strong_verbs', 'preposition_verbs', 'connectors', 'questions', 'pronouns') AND excluded.popup_json != '{}' THEN excluded.popup_json
                            WHEN words.popup_json = '{}' AND excluded.popup_json != '{}' THEN excluded.popup_json
                            ELSE words.popup_json
                        END,
                        source_list = CASE
                            WHEN excluded.source_list IN ('strong_verbs', 'preposition_verbs', 'connectors', 'questions', 'pronouns') THEN excluded.source_list
                            ELSE words.source_list
                        END
                    """,
                    (
                        item["lemma"],
                        item["display_headword"],
                        item["spoken_lemma"],
                        item["translation"],
                        item["pos"],
                        item["gender"],
                        item["plural"],
                        item["lesson_date"],
                        source_name,
                        json.dumps(item["morphology"], ensure_ascii=False),
                        popup_str,
                        now,
                    ),
                )
                if cur.rowcount == 1:
                    added += 1
                w_row = conn.execute("SELECT id FROM words WHERE lemma = ?", (item["lemma"],)).fetchone()
                if w_row:
                    extra_mods = list(item["modules"])
                    if source_name == "strong_verbs" and "strong_verbs" not in extra_mods:
                        extra_mods.append("strong_verbs")
                    if source_name == "preposition_verbs" and "rektion" not in extra_mods:
                        extra_mods.append("rektion")
                    if source_name == "connectors" and "connectors" not in extra_mods:
                        extra_mods.append("connectors")
                    if source_name == "questions" and "questions" not in extra_mods:
                        extra_mods.append("questions")
                    if source_name == "pronouns" and "pronouns" not in extra_mods:
                        extra_mods.append("pronouns")
                    for mod_slug in extra_mods:
                        conn.execute(
                            "INSERT OR IGNORE INTO word_modules (word_id, module_slug) VALUES (?, ?)",
                            (w_row["id"], mod_slug),
                        )

        # Синхронізуємо картки, які вже мають речення (переводимо їх у learning / mastered)
        # Не додаємо до словника слів довгі речення із «Фраз з життя» без фокусного слова
        zashkvar_lemmas = {
            normalize_lemma(r["word_lemma"])
            for r in conn.execute(
                "SELECT DISTINCT word_lemma FROM item_progress WHERE needs_review = 1 AND word_lemma != ''"
            ).fetchall()
        }
        card_rows = conn.execute(
            """
            SELECT c.*, COALESCE(r.recall_streak, 0) AS streak
            FROM cards AS c
            LEFT JOIN review_state AS r ON r.card_id = c.id
            """
        ).fetchall()

        for c in card_rows:
            if c["category"] == "⚡ Фрази з життя" and not bool(c["has_focus_word"]):
                continue
            lemma = normalize_lemma(c["headword"])
            if not lemma:
                continue
            valid_lemmas.add(lemma)
            spoken = clean_spoken_lemma(c["headword"])
            pos, gender, plural, morph, modules = classify_entry(c["headword"], lemma)
            pos = c["part_of_speech"] or pos
            gender = c["gender"] or gender
            plural = c["plural"] or plural
            has_zashkvar = lemma in zashkvar_lemmas
            # Єдине джерело істини для mastered — compute_word_mastery_map(sync_db_status=True);
            # sync_master_vocabulary() лише гарантує, що картка не лишається у backlog
            status = "learning"

            conn.execute(
                """
                INSERT INTO words (
                    lemma, display_headword, spoken_lemma, translation,
                    pos, gender, plural, status, source_list, morphology_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active_cards', ?, ?)
                ON CONFLICT(lemma) DO UPDATE SET
                    status = CASE
                        WHEN words.status_manual = 1 THEN words.status
                        WHEN words.status = 'backlog' THEN 'learning'
                        WHEN words.status = 'mastered' AND ? = 1 THEN 'learning'
                        ELSE words.status
                    END,
                    plural = CASE WHEN excluded.plural != '' THEN excluded.plural ELSE words.plural END,
                    gender = CASE WHEN excluded.gender != '' THEN excluded.gender ELSE words.gender END
                """,
                (
                    lemma,
                    c["headword"],
                    spoken,
                    c["translation"],
                    pos,
                    gender,
                    plural,
                    status,
                    json.dumps(morph, ensure_ascii=False),
                    now,
                    1 if has_zashkvar else 0,
                ),
            )
            w_row = conn.execute("SELECT id FROM words WHERE lemma = ?", (lemma,)).fetchone()
            if w_row:
                for mod_slug in modules:
                    conn.execute(
                        "INSERT OR IGNORE INTO word_modules (word_id, module_slug) VALUES (?, ?)",
                        (w_row["id"], mod_slug),
                    )

        # Видаляємо застарілі записи-сміття (сирі речення/вигуки/дублі), яких більше немає у чистих словниках
        if valid_lemmas:
            existing_rows = conn.execute("SELECT id, lemma FROM words").fetchall()
            stale_ids = [(r["id"],) for r in existing_rows if r["lemma"] not in valid_lemmas]
            if stale_ids:
                conn.executemany("DELETE FROM words WHERE id = ?", stale_ids)

        # Індексуємо канонічні попапи з токенів речень та будуємо перехресний індекс sentence_words
        word_lookup: dict[str, int] = {}
        for w in conn.execute("SELECT id, lemma, spoken_lemma FROM words").fetchall():
            word_lookup[w["lemma"].lower()] = w["id"]
            word_lookup[w["spoken_lemma"].lower()] = w["id"]
            # Також ключ без артикля для іменників: "der Schlüssel" -> "schlüssel"
            bare = re.sub(r"^(der|die|das)\s+", "", w["lemma"], flags=re.IGNORECASE).strip().lower()
            if bare and bare not in word_lookup:
                word_lookup[bare] = w["id"]

        sent_rows = conn.execute(
            "SELECT s.id, s.de, s.tokens_json, c.headword FROM sentences AS s JOIN cards AS c ON c.id = s.card_id"
        ).fetchall()

        for s in sent_rows:
            primary_lemma = normalize_lemma(s["headword"]).lower()
            primary_wid = word_lookup.get(primary_lemma)
            if primary_wid:
                conn.execute(
                    "INSERT OR REPLACE INTO sentence_words (sentence_id, word_id, role) VALUES (?, ?, 'primary')",
                    (s["id"], primary_wid),
                )

            tokens = json.loads(s["tokens_json"] or "[]")
            for tok in tokens:
                popup = tok.get("popup") or {}
                candidates = [
                    (tok.get("lemma") or "").lower(),
                    (popup.get("singular_nom") or "").lower(),
                    (popup.get("infinitive") or "").lower(),
                    (tok.get("word") or "").lower(),
                ]
                matched_wid = next((word_lookup[k] for k in candidates if k and k in word_lookup), None)
                if matched_wid:
                    if matched_wid != primary_wid:
                        conn.execute(
                            "INSERT OR IGNORE INTO sentence_words (sentence_id, word_id, role) VALUES (?, ?, 'cross')",
                            (s["id"], matched_wid),
                        )
                    if popup:
                        conn.execute(
                            """
                            UPDATE words
                            SET popup_json = CASE WHEN popup_json = '{}' THEN ? ELSE popup_json END
                            WHERE id = ?
                            """,
                            (json.dumps(popup, ensure_ascii=False), matched_wid),
                        )

        total_words = conn.execute("SELECT COUNT(*) FROM words").fetchone()[0]
        total_links = conn.execute("SELECT COUNT(*) FROM sentence_words").fetchone()[0]

    return {"added": added, "total_words": total_words, "sentence_word_links": total_links}


CARD_FIELDS = ("translation", "pack_type", "part_of_speech", "gender", "plural", "forms_summary")
SENTENCE_FIELDS = (
    "level", "de", "uk", "source", "grammar_tags_json", "complexity_notes_json",
    "tokens_json", "sort_order",
)


def sentence_values(sentence, index):
    order = {"просте": 1, "середнє": 2, "складніше": 3}
    return (
        sentence.level, sentence.de, sentence.uk, sentence.source,
        json.dumps(sentence.grammar_tags, ensure_ascii=False),
        json.dumps(sentence.complexity_notes, ensure_ascii=False),
        json.dumps([token.model_dump(exclude_unset=True) for token in sentence.tokens], ensure_ascii=False),
        order.get(sentence.level, index + 1),
    )


def sentence_plan(old, new):
    remaining = list(old)
    matches = [None] * len(new)
    for same in (
        lambda row, values: row["de"] == values[1] and row["uk"] == values[2],
        lambda row, values: row["de"] == values[1] or row["uk"] == values[2],
        lambda row, values: row["level"] == values[0],
    ):
        for index, values in enumerate(new):
            if matches[index] is None:
                match = next((row for row in remaining if same(row, values)), None)
                if match is not None:
                    remaining.remove(match)
                    matches[index] = match
    return list(zip(matches, new)), remaining


def same_sentence(row, values):
    return row is not None and all(
        json.loads(row[field]) == json.loads(value) if field.endswith("_json") else row[field] == value
        for field, value in zip(SENTENCE_FIELDS, values)
    )


def apply_sentences(conn, card_id, changes, removed):
    pending = []
    conn.executemany("DELETE FROM sentences WHERE id = ?", [(row["id"],) for row in removed])
    for old, values in changes:
        if old is None:
            cursor = conn.execute(
                f"INSERT INTO sentences (card_id, {', '.join(SENTENCE_FIELDS)}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (card_id, *values),
            )
            pending.append(cursor.lastrowid)
        elif not same_sentence(old, values):
            audio = (
                old["audio_de_normal"] if old["de"] == values[1] else "",
                old["audio_de_slow"] if old["de"] == values[1] else "",
                old["audio_uk"] if old["uk"] == values[2] else "",
            )
            assignments = ", ".join(f"{field} = ?" for field in SENTENCE_FIELDS)
            conn.execute(
                f"UPDATE sentences SET {assignments}, audio_de_normal = ?, audio_de_slow = ?, audio_uk = ? WHERE id = ?",
                (*values, *audio, old["id"]),
            )
            if not all(audio):
                pending.append(old["id"])
    return pending


def import_pack_data(pack: Pack, *, preview: bool = False) -> Dict[str, Any]:
    init_db()
    now = datetime.now().isoformat(timespec="seconds")
    counts = {"new": 0, "changed": 0, "unchanged": 0}
    result = {"counts": counts, "pack_id": None, "imported_cards": 0, "imported_sentences": 0,
              "card_ids": [], "audio_sentence_ids": []}
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN" if preview else "BEGIN IMMEDIATE")
        for card in pack.cards:
            category = card.category or pack.category
            existing = conn.execute(
                "SELECT * FROM cards WHERE headword = ? AND category = ?",
                (card.headword, category),
            ).fetchone()
            values = (card.translation.strip(), card.pack_type or pack.pack_type,
                      card.part_of_speech, card.gender, card.plural, card.forms_summary)
            old = conn.execute(
                "SELECT * FROM sentences WHERE card_id = ? ORDER BY sort_order, id", (existing["id"],)
            ).fetchall() if existing else []
            changes, removed = sentence_plan(old, [
                sentence_values(sentence, index) for index, sentence in enumerate(card.sentences)
            ])
            identical = existing and tuple(existing[field] for field in CARD_FIELDS) == values
            identical = identical and not removed and all(same_sentence(row, new) for row, new in changes)
            if identical:
                counts["unchanged"] += 1
                continue
            counts["changed" if existing else "new"] += 1
            if preview:
                continue

            if result["pack_id"] is None:
                pack_row = conn.execute(
                    "SELECT id FROM packs WHERE pack_title = ? AND category = ? AND pack_type = ? ORDER BY id DESC LIMIT 1",
                    (pack.pack_title, pack.category, pack.pack_type),
                ).fetchone()
                if pack_row:
                    result["pack_id"] = pack_row["id"]
                    conn.execute("UPDATE packs SET description = ? WHERE id = ?", (pack.description, pack_row["id"]))
                else:
                    cursor = conn.execute(
                        "INSERT INTO packs (pack_title, category, pack_type, description, created_at) VALUES (?, ?, ?, ?, ?)",
                        (pack.pack_title, pack.category, pack.pack_type, pack.description, now),
                    )
                    result["pack_id"] = cursor.lastrowid
            pack_id = result["pack_id"]
            if existing:
                card_id = existing["id"]
                assignments = ", ".join(f"{field} = ?" for field in CARD_FIELDS)
                conn.execute(f"UPDATE cards SET pack_id = ?, {assignments} WHERE id = ?", (pack_id, *values, card_id))
            else:
                cursor = conn.execute(
                    f"INSERT INTO cards (pack_id, headword, category, {', '.join(CARD_FIELDS)}, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (pack_id, card.headword, category, *values, now),
                )
                card_id = cursor.lastrowid

            result["card_ids"].append(card_id)
            result["imported_cards"] += 1
            result["imported_sentences"] += len(changes)
            result["audio_sentence_ids"].extend(apply_sentences(conn, card_id, changes, removed))

    if not preview and result["imported_cards"] > 0:
        sync_master_vocabulary()
    return result


def get_cards_metadata() -> Dict[str, Any]:
    """Швидкий SQL-запит категорій і лічильників без повторного парсингу JSON усіх речень."""
    init_db()
    with closing(get_connection()) as conn:
        categories = [
            r[0]
            for r in conn.execute("SELECT DISTINCT category FROM cards ORDER BY category ASC").fetchall()
        ]
        total_cards = conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
        total_sentences = conn.execute("SELECT COUNT(*) FROM sentences").fetchone()[0]
    return {
        "categories": categories,
        "total_cards": total_cards,
        "total_sentences": total_sentences,
    }


def _build_popup_index(conn: sqlite3.Connection) -> dict[str, dict]:
    index: dict[str, dict] = {}
    rows = conn.execute("SELECT lemma, spoken_lemma, popup_json FROM words WHERE popup_json != '{}'").fetchall()
    for r in rows:
        popup = json.loads(r["popup_json"])
        index[r["lemma"].lower()] = popup
        index[r["spoken_lemma"].lower()] = popup
        bare = re.sub(r"^(der|die|das)\s+", "", r["lemma"], flags=re.IGNORECASE).strip().lower()
        if bare and bare not in index:
            index[bare] = popup
    return index


def get_all_cards(
    pack_type: Optional[str] = None,
    category: Optional[str] = None,
    search: Optional[str] = None,
) -> List[Dict[str, Any]]:
    init_db()
    conn = get_connection()

    query = "SELECT * FROM cards WHERE 1=1"
    params: List[Any] = []

    if pack_type and pack_type != "all":
        query += " AND pack_type = ?"
        params.append(pack_type)

    if category and category != "all":
        query += " AND category = ?"
        params.append(category)

    if search:
        query += (
            " AND (headword LIKE ? OR translation LIKE ? OR category LIKE ?"
            " OR EXISTS (SELECT 1 FROM sentences AS s WHERE s.card_id = cards.id AND (s.de LIKE ? OR s.uk LIKE ?)))"
        )
        like_q = f"%{search}%"
        params.extend([like_q, like_q, like_q, like_q, like_q])

    query += " ORDER BY id ASC"
    card_rows = conn.execute(query, params).fetchall()
    if not card_rows:
        conn.close()
        return []

    popup_index = _build_popup_index(conn)
    card_ids = [r["id"] for r in card_rows]
    placeholders = ",".join("?" for _ in card_ids)
    all_sent_rows = conn.execute(
        f"SELECT * FROM sentences WHERE card_id IN ({placeholders}) ORDER BY card_id ASC, sort_order ASC, id ASC",
        card_ids,
    ).fetchall()
    sents_by_card: dict[int, list] = {}
    for s in all_sent_rows:
        sents_by_card.setdefault(s["card_id"], []).append(s)

    result = []
    for row in card_rows:
        card_dict = dict(row)
        card_dict["spoken_lemma"] = clean_spoken_lemma(card_dict["headword"])
        sent_rows = sents_by_card.get(row["id"], [])

        sentences = []
        for s in sent_rows:
            s_dict = dict(s)
            s_dict["grammar_tags"] = json.loads(s_dict.pop("grammar_tags_json", "[]"))
            s_dict["complexity_notes"] = json.loads(
                s_dict.pop("complexity_notes_json", "[]")
            )
            tokens = json.loads(s_dict.pop("tokens_json", "[]"))
            # Автоматичне підтягування нормалізованого попапу зі словника words, якщо токен компактний
            for tok in tokens:
                if not tok.get("popup"):
                    key = (tok.get("lemma") or tok.get("word") or "").lower()
                    if key in popup_index:
                        tok["popup"] = popup_index[key]
            s_dict["tokens"] = tokens
            sentences.append(s_dict)

        card_dict["sentences"] = sentences
        result.append(card_dict)

    conn.close()
    return result


def get_known_vocabulary(*, reviewed_only: bool = False) -> List[Dict[str, Any]]:
    init_db()
    with closing(get_connection()) as conn:
        if reviewed_only:
            rows = conn.execute(
                """
                SELECT headword, translation, category, part_of_speech, mastery_level
                FROM cards
                WHERE id IN (SELECT card_id FROM review_state WHERE recall_streak >= 2)
                  AND has_focus_word = 1
                ORDER BY id ASC
                """
            ).fetchall()
            seen = {normalize_lemma(r["headword"]) for r in rows}
            result = [dict(r) for r in rows]
            # Долучаємо слова зі словника words зі статусом mastered (без дублів)
            mastered_words = conn.execute(
                """
                SELECT display_headword, lemma, translation, source_list, pos
                FROM words
                WHERE status = 'mastered'
                ORDER BY id ASC
                """
            ).fetchall()
            for w in mastered_words:
                if w["lemma"] not in seen:
                    result.append({
                        "headword": w["display_headword"],
                        "translation": w["translation"],
                        "category": w["source_list"],
                        "part_of_speech": w["pos"],
                        "mastery_level": 2,
                    })
                    seen.add(w["lemma"])
            return result

        rows = conn.execute(
            "SELECT headword, translation, category, part_of_speech, mastery_level FROM cards WHERE has_focus_word = 1 ORDER BY id ASC"
        ).fetchall()
        seen = {normalize_lemma(r["headword"]) for r in rows}
        result = [dict(r) for r in rows]
        word_rows = conn.execute(
            "SELECT display_headword, lemma, translation, source_list, pos, status FROM words ORDER BY id ASC"
        ).fetchall()
        for w in word_rows:
            if w["lemma"] not in seen:
                result.append({
                    "headword": w["display_headword"],
                    "translation": w["translation"],
                    "category": w["source_list"],
                    "part_of_speech": w["pos"],
                    "mastery_level": 2 if w["status"] == "mastered" else (1 if w["status"] == "learning" else 0),
                })
                seen.add(w["lemma"])
        return result


def get_module_word_counts() -> Dict[str, int]:
    """Single GROUP BY query returning word counts per grammar module (replaces 10× N+1 queries)."""
    init_db()
    with closing(get_connection()) as conn:
        rows = conn.execute(
            "SELECT module_slug, COUNT(DISTINCT word_id) AS cnt FROM word_modules GROUP BY module_slug"
        ).fetchall()
    return {r["module_slug"]: int(r["cnt"]) for r in rows}


def sample_vocab_for_prompt(limit: int = 24) -> List[Dict[str, Any]]:
    """
    Розумний семплер слів (Smart i+1 Sampler) для перехресних речень:
    пріоритезує слова у статусі learning з найменшим покриттям у перехресних реченнях
    та нещодавні слова з backlog.
    """
    init_db()
    with closing(get_connection()) as conn:
        count = conn.execute("SELECT COUNT(*) FROM words").fetchone()[0]
    if count == 0:
        sync_master_vocabulary()

    with closing(get_connection()) as conn:
        rows = conn.execute(
            """
            SELECT w.lemma, w.display_headword, w.translation, w.pos, w.status,
                   COUNT(sw.sentence_id) AS coverage_count
            FROM words AS w
            LEFT JOIN sentence_words AS sw ON sw.word_id = w.id
            GROUP BY w.id
            ORDER BY
                CASE w.status WHEN 'learning' THEN 0 WHEN 'mastered' THEN 1 ELSE 2 END ASC,
                coverage_count ASC,
                w.lesson_date DESC,
                w.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_dictionary_words(
    pos: Optional[str] = None,
    status: Optional[str] = None,
    module_slug: Optional[str] = None,
    source_list: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 1000,
) -> Dict[str, Any]:
    init_db()
    with closing(get_connection()) as conn:
        if conn.execute("SELECT COUNT(*) FROM words").fetchone()[0] == 0:
            conn.close()
            sync_master_vocabulary()

    with closing(get_connection()) as conn:
        query = """
            SELECT w.*,
                   COUNT(DISTINCT sw.sentence_id) AS sentence_count,
                   GROUP_CONCAT(DISTINCT wm.module_slug) AS modules_csv
            FROM words AS w
            LEFT JOIN sentence_words AS sw ON sw.word_id = w.id
            LEFT JOIN word_modules AS wm ON wm.word_id = w.id
            WHERE 1=1
        """
        params: list[Any] = []
        if pos and pos != "all":
            query += " AND w.pos = ?"
            params.append(pos)
        if status and status != "all":
            query += " AND w.status = ?"
            params.append(status)
        if module_slug and module_slug != "all":
            query += " AND EXISTS (SELECT 1 FROM word_modules AS wm2 WHERE wm2.word_id = w.id AND wm2.module_slug = ?)"
            params.append(module_slug)
        if source_list and source_list != "all":
            query += " AND w.source_list = ?"
            params.append(source_list)
        if search:
            query += " AND (w.display_headword LIKE ? OR w.lemma LIKE ? OR w.translation LIKE ?)"
            like = f"%{search}%"
            params.extend([like, like, like])

        query += " GROUP BY w.id ORDER BY CASE w.status WHEN 'learning' THEN 0 WHEN 'mastered' THEN 1 ELSE 2 END, w.lesson_date DESC, w.id ASC LIMIT ?"
        params.append(limit)
        rows = conn.execute(query, params).fetchall()

        pos_counts = {
            r["pos"]: r["cnt"]
            for r in conn.execute("SELECT pos, COUNT(*) AS cnt FROM words GROUP BY pos").fetchall()
        }
        status_counts = {
            r["status"]: r["cnt"]
            for r in conn.execute("SELECT status, COUNT(*) AS cnt FROM words GROUP BY status").fetchall()
        }
        source_counts = {
            r["source_list"]: r["cnt"]
            for r in conn.execute("SELECT source_list, COUNT(*) AS cnt FROM words GROUP BY source_list").fetchall()
        }
        total = conn.execute("SELECT COUNT(*) FROM words").fetchone()[0]
        card_lemmas = {
            normalize_lemma(r["headword"])
            for r in conn.execute("SELECT headword FROM cards WHERE has_focus_word = 1").fetchall()
        }

    words_list = []
    for r in rows:
        d = dict(r)
        d["morphology"] = json.loads(d.pop("morphology_json", "{}"))
        d["modules"] = d.pop("modules_csv").split(",") if d.get("modules_csv") else []
        d.pop("modules_csv", None)
        d.pop("popup_json", None)
        d["has_card"] = d.get("lemma") in card_lemmas
        words_list.append(d)

    return {
        "words": words_list,
        "total": total,
        "filtered_count": len(words_list),
        "pos_counts": pos_counts,
        "status_counts": status_counts,
        "source_counts": source_counts,
    }


def update_word_record(word_id: int, status: Optional[str] = None, is_favorite: Optional[int] = None) -> bool:
    init_db()
    with closing(get_connection()) as conn, conn:
        wrow = conn.execute("SELECT id, lemma FROM words WHERE id = ?", (word_id,)).fetchone()
        if not wrow:
            return False
        if status == "auto":
            lemma = wrow["lemma"]
            has_card = any(
                normalize_lemma(crow["headword"]) == lemma
                for crow in conn.execute("SELECT headword FROM cards WHERE has_focus_word = 1").fetchall()
            )
            # Єдине джерело істини: api_update_word одразу після цього викликає compute_word_mastery_map(sync_db_status=True),
            # а для слів без активної картки повертаємо backlog
            recomputed = "learning" if has_card else "backlog"
            conn.execute(
                "UPDATE words SET status = ?, status_manual = 0 WHERE id = ?",
                (recomputed, word_id),
            )
        elif status in {"backlog", "learning", "mastered"}:
            conn.execute(
                "UPDATE words SET status = ?, status_manual = 1 WHERE id = ?",
                (status, word_id),
            )
        if is_favorite is not None:
            conn.execute("UPDATE words SET is_favorite = ? WHERE id = ?", (int(bool(is_favorite)), word_id))
    return True


def add_live_phrase(de_text: str, uk_text: str, focus_word: str = "", note: str = "") -> Dict[str, Any]:
    """Додає «Фразу з життя» як живу картку/речення і автоматично індексує перехресні слова зі словника."""
    init_db()
    clean_de = de_text.strip()
    clean_uk = uk_text.strip()
    clean_focus = focus_word.strip()
    has_focus = 1 if clean_focus else 0
    now = datetime.now().isoformat(timespec="seconds")
    category = "⚡ Фрази з життя"
    headword = clean_focus or (clean_de[:38] + ("…" if len(clean_de) > 38 else ""))

    with closing(get_connection()) as conn, conn:
        # Unicode-безпечна дедуплікація (casefold коректно обробляє ä/ö/ü/ß)
        de_cf = clean_de.casefold()
        existing_sent = next(
            (
                r for r in conn.execute("SELECT id, card_id, de FROM sentences").fetchall()
                if (r["de"] or "").strip().casefold() == de_cf
            ),
            None,
        )
        if existing_sent:
            if has_focus:
                c_row = conn.execute(
                    "SELECT id, has_focus_word FROM cards WHERE id = ?",
                    (existing_sent["card_id"],),
                ).fetchone()
                if c_row and not c_row["has_focus_word"]:
                    cnt = conn.execute(
                        "SELECT COUNT(*) FROM sentences WHERE card_id = ?", (c_row["id"],)
                    ).fetchone()[0]
                    if cnt == 1:
                        conn.execute(
                            "UPDATE cards SET headword = ?, has_focus_word = 1 WHERE id = ?",
                            (clean_focus, c_row["id"]),
                        )
            return {
                "card_id": existing_sent["card_id"],
                "sentence_id": existing_sent["id"],
                "matched_tokens": 0,
                "duplicate": True,
            }

        pack_row = conn.execute(
            "SELECT id FROM packs WHERE pack_title = ? AND category = ?",
            (category, category),
        ).fetchone()
        if pack_row:
            pack_id = pack_row["id"]
        else:
            pack_id = conn.execute(
                "INSERT INTO packs (pack_title, category, pack_type, description, created_at) VALUES (?, ?, 'word_list', 'Власні живі фрази з уроків і життя', ?)",
                (category, category, now),
            ).lastrowid

        card_row = conn.execute(
            "SELECT id FROM cards WHERE headword = ? AND category = ?",
            (headword, category),
        ).fetchone()
        if card_row:
            card_id = card_row["id"]
            if has_focus:
                conn.execute("UPDATE cards SET has_focus_word = 1 WHERE id = ?", (card_id,))
        else:
            card_id = conn.execute(
                """
                INSERT INTO cards (pack_id, headword, translation, category, pack_type, part_of_speech, has_focus_word, created_at)
                VALUES (?, ?, ?, ?, 'word_list', 'phrase', ?, ?)
                """,
                (pack_id, headword, clean_uk, category, has_focus, now),
            ).lastrowid

        notes = [note.strip()] if note.strip() else ["Додано власноруч із живого контексту."]
        # Автоматично знаходимо знайомі слова зі словника (включно з відмінюваними формами) для підкреслення
        word_rows = conn.execute(
            "SELECT id, lemma, spoken_lemma, pos, gender, translation, morphology_json, popup_json FROM words"
        ).fetchall()
        by_bare: dict[str, sqlite3.Row] = {}
        for wr in word_rows:
            bare = re.sub(r"^(der|die|das)\s+", "", wr["spoken_lemma"], flags=re.IGNORECASE).strip()
            if len(bare) >= 3:
                by_bare[bare.lower()] = wr
            try:
                morph = json.loads(wr["morphology_json"] or "{}")
            except Exception:
                morph = {}
            for mkey in ("praesens_er", "praeteritum", "perfekt", "plural"):
                mval = str(morph.get(mkey) or "").strip()
                if not mval:
                    continue
                mtoks = re.findall(r"[A-Za-zÄÖÜäöüß]+", mval)
                if mtoks:
                    cand = mtoks[-1].lower()
                    if len(cand) >= 3 and cand not in {"hat", "ist", "sich", "der", "die", "das"} and cand not in by_bare:
                        by_bare[cand] = wr

        tokens = []
        for token_str in re.findall(r"[A-Za-zÄÖÜäöüß\-]+", clean_de):
            low = token_str.lower()
            match = by_bare.get(low)
            if match:
                mpos = match["pos"]
                if mpos == "noun":
                    pos_tag = f"noun_{match['gender'] or 'm'}"
                elif mpos == "verb":
                    pos_tag = "verb"
                elif mpos in {"connector", "question"}:
                    pos_tag = "conj"
                else:
                    pos_tag = mpos or "conj"
                popup = json.loads(match["popup_json"]) if match["popup_json"] != "{}" else {
                    "type": "noun" if mpos == "noun" else "conj",
                    "singular_nom": match["spoken_lemma"],
                    "plural_nom": "—",
                    "title": f"{match['spoken_lemma']} — {match['translation']}",
                    "explanation": match["translation"],
                }
                tokens.append({
                    "word": token_str,
                    "lemma": match["lemma"],
                    "pos": pos_tag,
                    "context_role": f"Слово з твого словника: {match['translation']}",
                    "popup": popup,
                })

        sent_id = conn.execute(
            """
            INSERT INTO sentences (card_id, level, de, uk, source, grammar_tags_json, complexity_notes_json, tokens_json, sort_order)
            VALUES (?, 'жива фраза', ?, ?, '⚡ Фраза з життя', ?, ?, ?, 1)
            """,
            (
                card_id,
                clean_de,
                clean_uk,
                json.dumps(["Фраза з життя"], ensure_ascii=False),
                json.dumps(notes, ensure_ascii=False),
                json.dumps(tokens, ensure_ascii=False),
            ),
        ).lastrowid

    sync_master_vocabulary()
    return {"card_id": card_id, "sentence_id": sent_id, "matched_tokens": len(tokens), "duplicate": False}


def record_exercise_attempt(
    exercise_type: str,
    is_correct: bool,
    module_slug: str = "",
    word_lemma: str = "",
    grammar_tag: str = "",
    item_key: str = "",
    revealed: bool = False,
    log_error: bool = True,
    same_screen_retry: bool = False,
    used_hint: bool = False,
) -> Dict[str, Any]:
    init_db()
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat(timespec="seconds")
    today = learning_day_str(now_dt)
    used_hint = bool(used_hint)
    effective_ok = bool(is_correct) and not bool(revealed) and not used_hint
    same_screen = bool(same_screen_retry) or (
        not log_error and bool(is_correct) and not revealed and not used_hint
    )
    norm_lemma = normalize_lemma(word_lemma) if word_lemma else ""

    item_state: Dict[str, Any] = {}
    with closing(get_connection()) as conn, conn:
        if log_error and not used_hint and not same_screen:
            conn.execute(
                """
                INSERT INTO error_log (exercise_type, module_slug, word_lemma, grammar_tag, is_correct, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (exercise_type, module_slug, word_lemma, grammar_tag, 1 if effective_ok else 0, now_iso),
            )

        if item_key:
            prev = conn.execute(
                "SELECT attempts, correct_count, fail_count, streak, needs_review, resolution_state FROM item_progress WHERE item_key = ?",
                (item_key,),
            ).fetchone()
            prev_attempts = prev["attempts"] if prev else 0
            prev_correct = prev["correct_count"] if prev else 0
            prev_fail = prev["fail_count"] if prev else 0
            prev_streak = prev["streak"] if prev else 0
            prev_needs = bool(prev["needs_review"]) if prev else False
            attempts = prev_attempts + 1

            if used_hint:
                correct_count = prev_correct
                fail_count = prev_fail
                streak = 0
                needs_review = 1 if prev_needs else 0
                resolution_state = "hint_pending"
                next_due_iso = (now_dt + timedelta(days=1)).isoformat(timespec="seconds")
                status = "hinted"
            elif effective_ok and same_screen:
                correct_count = prev_correct + 1
                fail_count = prev_fail
                streak = prev_streak
                needs_review = 1
                resolution_state = "fixed_same_screen"
                next_due_iso = now_iso
                status = "failed"
            elif effective_ok:
                correct_count = prev_correct + 1
                fail_count = prev_fail
                streak = prev_streak + 1
                needs_review = 0
                resolution_state = "none"
                days = 3 if streak == 1 else (14 if streak == 2 else 45)
                next_due_iso = (now_dt + timedelta(days=days)).isoformat(timespec="seconds")
                status = "passed"
            else:
                correct_count = prev_correct
                fail_count = prev_fail + 1
                streak = 0
                needs_review = 1
                resolution_state = "error_pending"
                next_due_iso = now_iso
                status = "failed"

            conn.execute(
                """
                INSERT INTO item_progress (
                    item_key, exercise_type, module_slug, word_lemma, grammar_tag,
                    attempts, correct_count, fail_count, streak, needs_review,
                    last_seen_at, next_due_at, resolution_state
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(item_key) DO UPDATE SET
                    exercise_type = excluded.exercise_type,
                    module_slug = CASE WHEN excluded.module_slug != '' THEN excluded.module_slug ELSE item_progress.module_slug END,
                    word_lemma = CASE WHEN excluded.word_lemma != '' THEN excluded.word_lemma ELSE item_progress.word_lemma END,
                    grammar_tag = CASE WHEN excluded.grammar_tag != '' THEN excluded.grammar_tag ELSE item_progress.grammar_tag END,
                    attempts = excluded.attempts,
                    correct_count = excluded.correct_count,
                    fail_count = excluded.fail_count,
                    streak = excluded.streak,
                    needs_review = excluded.needs_review,
                    last_seen_at = excluded.last_seen_at,
                    next_due_at = excluded.next_due_at,
                    resolution_state = excluded.resolution_state
                """,
                (
                    item_key,
                    exercise_type,
                    module_slug,
                    norm_lemma or word_lemma,
                    grammar_tag,
                    attempts,
                    correct_count,
                    fail_count,
                    streak,
                    needs_review,
                    now_iso,
                    next_due_iso,
                    resolution_state,
                ),
            )
            item_state = {
                "item_key": item_key,
                "status": status,
                "needs_review": needs_review,
                "resolution_state": resolution_state,
                "streak": streak,
                "attempts": attempts,
                "next_due_at": next_due_iso,
            }

        if norm_lemma and exercise_type not in STANDALONE_EXERCISES:
            has_active_error = (
                conn.execute(
                    "SELECT 1 FROM item_progress WHERE word_lemma = ? AND needs_review = 1 LIMIT 1",
                    (norm_lemma,),
                ).fetchone()
                is not None
            )
            card_rows = [
                crow
                for crow in conn.execute("SELECT id, headword FROM cards").fetchall()
                if normalize_lemma(crow["headword"]) == norm_lemma
            ]
            if card_rows:
                if used_hint:
                    # Підказка не карає слово і не змінює розклад пам'яті
                    pass
                elif not effective_ok:
                    tomorrow_iso = (now_dt + timedelta(days=1)).isoformat()
                    for crow in card_rows:
                        prev_rs = conn.execute(
                            "SELECT * FROM review_state WHERE card_id = ?", (crow["id"],)
                        ).fetchone()
                        cur_stage = int(prev_rs["mastery_stage"] or 0) if prev_rs else 0
                        new_stage = step_back_on_error(cur_stage)
                        if prev_rs:
                            conn.execute(
                                """
                                UPDATE review_state
                                SET due_at = CASE WHEN due_at > ? THEN ? ELSE due_at END,
                                    recall_streak = 0,
                                    interval_minutes = CASE WHEN interval_minutes > ? THEN ? ELSE interval_minutes END,
                                    mastery_stage = ?
                                WHERE card_id = ?
                                """,
                                (
                                    tomorrow_iso,
                                    tomorrow_iso,
                                    DAY_MINUTES,
                                    DAY_MINUTES,
                                    new_stage,
                                    crow["id"],
                                ),
                            )
                        else:
                            conn.execute(
                                """
                                INSERT INTO review_state (
                                    card_id, due_at, interval_minutes, recall_streak,
                                    mastery_stage, last_stage_advance_day, preferred_direction
                                ) VALUES (?, ?, ?, 0, ?, '', 'de_to_uk')
                                """,
                                (crow["id"], tomorrow_iso, DAY_MINUTES, new_stage),
                            )
                    conn.execute(
                        "UPDATE words SET status = 'learning' WHERE lemma = ? AND status_manual = 0 AND status = 'mastered'",
                        (norm_lemma,),
                    )
                elif not same_screen:
                    act_group = exercise_group(exercise_type)
                    for crow in card_rows:
                        prev_rs = conn.execute(
                            "SELECT * FROM review_state WHERE card_id = ?", (crow["id"],)
                        ).fetchone()
                        cur_stage = int(prev_rs["mastery_stage"] or 0) if prev_rs else 0
                        cur_interval = int(prev_rs["interval_minutes"] or 0) if prev_rs else 0
                        cur_streak = int(prev_rs["recall_streak"] or 0) if prev_rs else 0
                        last_day = str(prev_rs["last_stage_advance_day"] or "") if prev_rs else ""
                        new_stage, new_interval, advanced, new_day = step_after_success(
                            cur_stage,
                            cur_interval,
                            last_day,
                            act_group,
                            today,
                            has_active_error=has_active_error,
                        )
                        due_iso = (now_dt + timedelta(minutes=new_interval)).isoformat(timespec="seconds")
                        pref_dir = "uk_to_de" if new_stage >= 3 else "de_to_uk"
                        conn.execute(
                            """
                            INSERT INTO review_state (
                                card_id, due_at, interval_minutes, recall_streak,
                                mastery_stage, last_stage_advance_day, preferred_direction
                            ) VALUES (?, ?, ?, ?, ?, ?, ?)
                            ON CONFLICT(card_id) DO UPDATE SET
                                due_at = excluded.due_at,
                                interval_minutes = excluded.interval_minutes,
                                recall_streak = excluded.recall_streak,
                                mastery_stage = excluded.mastery_stage,
                                last_stage_advance_day = excluded.last_stage_advance_day,
                                preferred_direction = excluded.preferred_direction
                            """,
                            (
                                crow["id"],
                                due_iso,
                                new_interval,
                                cur_streak + 1,
                                new_stage,
                                new_day,
                                pref_dir,
                            ),
                        )
                        item_state.update(
                            {
                                "word_mastery_stage": new_stage,
                                "word_next_due_at": due_iso,
                                "next_review_label": next_review_label(new_interval),
                            }
                        )
                        if new_stage >= 4:
                            conn.execute(
                                "UPDATE words SET status = 'mastered' WHERE lemma = ? AND status_manual = 0 AND status != 'backlog'",
                                (norm_lemma,),
                            )
                        elif new_stage >= 1:
                            conn.execute(
                                "UPDATE words SET status = 'learning' WHERE lemma = ? AND status_manual = 0 AND status != 'backlog'",
                                (norm_lemma,),
                            )

    return item_state


def get_item_progress_map() -> Dict[str, Dict[str, Any]]:
    init_db()
    with closing(get_connection()) as conn:
        rows = conn.execute("SELECT * FROM item_progress").fetchall()
    return {r["item_key"]: dict(r) for r in rows}


def get_weak_items_count() -> int:
    init_db()
    with closing(get_connection()) as conn:
        return int(
            conn.execute("SELECT COUNT(*) FROM item_progress WHERE needs_review = 1").fetchone()[0] or 0
        )


def get_weak_items_list(limit: int = 25) -> List[Dict[str, Any]]:
    init_db()
    with closing(get_connection()) as conn:
        rows = conn.execute(
            """
            SELECT * FROM item_progress
            WHERE needs_review = 1
            ORDER BY last_seen_at DESC, fail_count DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def sync_auto_word_status(word_lemma: str, target_status: str) -> None:
    """Оновлює статус слова в words автоматично (не чіпає status_manual=1 і не переводить backlog у learning без картки)."""
    if not word_lemma or target_status not in {"backlog", "learning", "mastered"}:
        return
    init_db()
    norm_l = normalize_lemma(word_lemma)
    with closing(get_connection()) as conn, conn:
        if target_status == "learning":
            conn.execute(
                "UPDATE words SET status = 'learning' WHERE lemma = ? AND status_manual = 0 AND status != 'backlog'",
                (norm_l,),
            )
        else:
            conn.execute(
                "UPDATE words SET status = ? WHERE lemma = ? AND status_manual = 0",
                (target_status, norm_l),
            )


def sync_auto_word_status_if_mastered(word_lemma: str, target_status: str) -> None:
    """Змінює статус слова лише якщо воно зараз mastered (напр., коли елемент став due)."""
    if not word_lemma or target_status not in {"backlog", "learning", "mastered"}:
        return
    init_db()
    norm_l = normalize_lemma(word_lemma)
    with closing(get_connection()) as conn, conn:
        conn.execute(
            "UPDATE words SET status = ? WHERE lemma = ? AND status_manual = 0 AND status = 'mastered'",
            (target_status, norm_l),
        )


def get_exercise_ratings() -> Dict[str, str]:
    init_db()
    with closing(get_connection()) as conn:
        rows = conn.execute(
            "SELECT exercise_key, rating FROM exercise_ratings ORDER BY exercise_key"
        ).fetchall()
    return {
        str(r["exercise_key"]): str(r["rating"])
        for r in rows
        if str(r["exercise_key"]) not in REMOVED_EXERCISE_TYPES
    }


def set_exercise_rating(exercise_key: str, rating: Optional[str]) -> Dict[str, str]:
    key = str(exercise_key or "").strip()
    if not key or len(key) > 80:
        raise ValueError("Некоректний ключ вправи.")
    init_db()
    with closing(get_connection()) as conn, conn:
        if rating is None:
            conn.execute("DELETE FROM exercise_ratings WHERE exercise_key = ?", (key,))
        else:
            if rating not in {"like", "meh", "drop"}:
                raise ValueError("Некоректна оцінка вправи.")
            now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
            conn.execute(
                """
                INSERT INTO exercise_ratings (exercise_key, rating, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(exercise_key) DO UPDATE SET
                    rating = excluded.rating,
                    updated_at = excluded.updated_at
                """,
                (key, rating, now_iso),
            )
    return get_exercise_ratings()


def export_progress_payload() -> Dict[str, Any]:
    """Експортує прогрес користування (без бібліотеки карток/речень) у JSON-знімок."""
    init_db()
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with closing(get_connection()) as conn:
        review_state = [
            dict(r)
            for r in conn.execute(
                """
                SELECT c.headword AS card_headword, c.category AS card_category,
                       r.due_at, r.interval_minutes, r.recall_streak, r.mastery_stage,
                       r.last_stage_advance_day, r.preferred_direction
                FROM review_state AS r JOIN cards AS c ON c.id = r.card_id
                ORDER BY c.headword, c.category
                """
            ).fetchall()
        ]
        review_history = [
            dict(r)
            for r in conn.execute(
                """
                SELECT c.headword AS card_headword, c.category AS card_category,
                       h.rating, h.reviewed_at, h.due_at
                FROM review_history AS h JOIN cards AS c ON c.id = h.card_id
                ORDER BY h.reviewed_at, h.id
                """
            ).fetchall()
        ]
        item_progress = [
            dict(r)
            for r in conn.execute(
                """
                SELECT item_key, exercise_type, module_slug, word_lemma, grammar_tag,
                       attempts, correct_count, fail_count, streak, needs_review,
                       last_seen_at, next_due_at, resolution_state
                FROM item_progress ORDER BY item_key
                """
            ).fetchall()
        ]
        error_log = [
            dict(r)
            for r in conn.execute(
                """
                SELECT exercise_type, module_slug, word_lemma, grammar_tag, is_correct, created_at
                FROM error_log ORDER BY created_at, id
                """
            ).fetchall()
            if str(r["exercise_type"] or "") not in REMOVED_EXERCISE_TYPES
        ]
        exercise_ratings = [
            dict(r)
            for r in conn.execute(
                "SELECT exercise_key, rating, updated_at FROM exercise_ratings ORDER BY exercise_key"
            ).fetchall()
            if str(r["exercise_key"] or "") not in REMOVED_EXERCISE_TYPES
        ]
        words = [
            dict(r)
            for r in conn.execute(
                "SELECT lemma, status, status_manual, is_favorite FROM words ORDER BY lemma"
            ).fetchall()
        ]
        cards = [
            dict(r)
            for r in conn.execute(
                "SELECT headword, category, mastery_level, is_favorite FROM cards ORDER BY headword, category"
            ).fetchall()
        ]
    return {
        "version": 1,
        "exported_at": now_iso,
        "review_state": review_state,
        "review_history": review_history,
        "item_progress": item_progress,
        "error_log": error_log,
        "exercise_ratings": exercise_ratings,
        "words": words,
        "cards": cards,
    }


def _progress_backup_rows(payload: Dict[str, Any], key: str) -> list[dict[str, Any]]:
    rows = payload.get(key, [])
    if rows is None:
        return []
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError(f"Поле {key} має бути списком об'єктів.")
    return rows


def _normalize_backup_datetime(value: Any, field: str, fallback: str) -> str:
    if value in (None, ""):
        return fallback
    if not isinstance(value, str):
        raise ValueError(f"Поле {field} має містити дату й час у форматі ISO.")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError(f"Некоректна дата у полі {field}.") from error
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def import_progress_payload(payload: Dict[str, Any]) -> Dict[str, int]:
    """Імпортує JSON-знімок прогресу, замінюючи поточні таблиці прогресу."""
    if not isinstance(payload, dict):
        raise ValueError("Файл прогресу має містити JSON-об'єкт.")
    raw_version = payload.get("version")
    if isinstance(raw_version, bool) or str(raw_version or "").strip() != "1":
        raise ValueError("Непідтримуваний формат файлу прогресу (очікується version: 1).")
    collection_names = (
        "review_state", "review_history", "item_progress", "error_log",
        "exercise_ratings", "words", "cards",
    )
    backup_rows = {name: _progress_backup_rows(payload, name) for name in collection_names}
    timestamp_fields = {
        "review_state": ("due_at",),
        "review_history": ("reviewed_at", "due_at"),
        "item_progress": ("last_seen_at", "next_due_at"),
        "error_log": ("created_at",),
        "exercise_ratings": ("updated_at",),
    }
    for collection, fields in timestamp_fields.items():
        for index, row in enumerate(backup_rows[collection]):
            for field in fields:
                if row.get(field) not in (None, ""):
                    _normalize_backup_datetime(row[field], f"{collection}[{index}].{field}", "")
    numeric_fields = {
        "review_state": ("interval_minutes", "recall_streak", "mastery_stage"),
        "item_progress": ("attempts", "correct_count", "fail_count", "streak"),
        "cards": ("mastery_level",),
    }
    for collection, fields in numeric_fields.items():
        for index, row in enumerate(backup_rows[collection]):
            for field in fields:
                if row.get(field) in (None, ""):
                    continue
                try:
                    int(row[field])
                except (TypeError, ValueError, OverflowError) as error:
                    raise ValueError(f"Некоректне число у полі {collection}[{index}].{field}.") from error
    init_db()
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    stats = {
        "review_state": 0,
        "review_history": 0,
        "item_progress": 0,
        "error_log": 0,
        "exercise_ratings": 0,
        "words": 0,
        "cards": 0,
        "skipped": 0,
    }
    with closing(get_connection()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            cards = conn.execute("SELECT id, headword, category FROM cards").fetchall()
            by_pair = {(str(c["headword"]), str(c["category"])): int(c["id"]) for c in cards}
            by_hw: Dict[str, list[int]] = {}
            for c in cards:
                by_hw.setdefault(str(c["headword"]), []).append(int(c["id"]))

            def resolve_card(row: Dict[str, Any]) -> Optional[int]:
                hw = str(row.get("card_headword") or "")
                cat = str(row.get("card_category") or "")
                cid = by_pair.get((hw, cat))
                if cid:
                    return cid
                ids = by_hw.get(hw) or []
                return ids[0] if len(ids) == 1 else None

            conn.execute("DELETE FROM review_state")
            conn.execute("DELETE FROM review_history")
            conn.execute("DELETE FROM item_progress")
            conn.execute("DELETE FROM error_log")
            conn.execute("DELETE FROM exercise_ratings")

            for row in backup_rows["review_state"]:
                cid = resolve_card(row)
                if not cid:
                    stats["skipped"] += 1
                    continue
                conn.execute(
                    """
                    INSERT OR REPLACE INTO review_state (
                        card_id, due_at, interval_minutes, recall_streak,
                        mastery_stage, last_stage_advance_day, preferred_direction
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cid,
                        _normalize_backup_datetime(row.get("due_at"), "review_state.due_at", now_iso),
                        int(row.get("interval_minutes") or 0),
                        int(row.get("recall_streak") or 0),
                        max(0, min(4, int(row.get("mastery_stage") or 0))),
                        str(row.get("last_stage_advance_day") or ""),
                        str(row.get("preferred_direction") or "de_to_uk"),
                    ),
                )
                stats["review_state"] += 1

            for row in backup_rows["review_history"]:
                cid = resolve_card(row)
                rating = str(row.get("rating") or "")
                if not cid or rating not in {"again", "hard", "good"}:
                    stats["skipped"] += 1
                    continue
                conn.execute(
                    "INSERT INTO review_history (card_id, rating, reviewed_at, due_at) VALUES (?, ?, ?, ?)",
                    (
                        cid,
                        rating,
                        _normalize_backup_datetime(row.get("reviewed_at"), "review_history.reviewed_at", now_iso),
                        _normalize_backup_datetime(row.get("due_at"), "review_history.due_at", now_iso),
                    ),
                )
                stats["review_history"] += 1

            for row in backup_rows["item_progress"]:
                ex_type = str(row.get("exercise_type") or "") if isinstance(row, dict) else ""
                if not row.get("item_key") or ex_type in REMOVED_EXERCISE_TYPES:
                    stats["skipped"] += 1
                    continue
                conn.execute(
                    """
                    INSERT OR REPLACE INTO item_progress (
                        item_key, exercise_type, module_slug, word_lemma, grammar_tag,
                        attempts, correct_count, fail_count, streak, needs_review,
                        last_seen_at, next_due_at, resolution_state
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(row["item_key"])[:200],
                        str(row.get("exercise_type") or ""),
                        str(row.get("module_slug") or ""),
                        str(row.get("word_lemma") or ""),
                        str(row.get("grammar_tag") or ""),
                        max(0, int(row.get("attempts") or 0)),
                        max(0, int(row.get("correct_count") or 0)),
                        max(0, int(row.get("fail_count") or 0)),
                        max(0, int(row.get("streak") or 0)),
                        1 if row.get("needs_review") else 0,
                        _normalize_backup_datetime(row.get("last_seen_at"), "item_progress.last_seen_at", now_iso),
                        _normalize_backup_datetime(row.get("next_due_at"), "item_progress.next_due_at", now_iso),
                        str(row.get("resolution_state") or "none"),
                    ),
                )
                stats["item_progress"] += 1

            for row in backup_rows["error_log"]:
                conn.execute(
                    """
                    INSERT INTO error_log (exercise_type, module_slug, word_lemma, grammar_tag, is_correct, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(row.get("exercise_type") or ""),
                        str(row.get("module_slug") or ""),
                        str(row.get("word_lemma") or ""),
                        str(row.get("grammar_tag") or ""),
                        1 if row.get("is_correct") else 0,
                        _normalize_backup_datetime(row.get("created_at"), "error_log.created_at", now_iso),
                    ),
                )
                stats["error_log"] += 1

            for row in backup_rows["exercise_ratings"]:
                ex_key = str(row.get("exercise_key") or "").strip() if isinstance(row, dict) else ""
                if (
                    not isinstance(row, dict)
                    or not ex_key
                    or ex_key in REMOVED_EXERCISE_TYPES
                    or str(row.get("rating")) not in {"like", "meh", "drop"}
                ):
                    stats["skipped"] += 1
                    continue
                conn.execute(
                    """
                    INSERT OR REPLACE INTO exercise_ratings (exercise_key, rating, updated_at)
                    VALUES (?, ?, ?)
                    """,
                    (
                        str(row["exercise_key"])[:80],
                        str(row["rating"]),
                        _normalize_backup_datetime(row.get("updated_at"), "exercise_ratings.updated_at", now_iso),
                    ),
                )
                stats["exercise_ratings"] += 1

            for row in backup_rows["words"]:
                if not isinstance(row, dict) or not row.get("lemma"):
                    stats["skipped"] += 1
                    continue
                status = str(row.get("status") or "")
                if status not in {"backlog", "learning", "mastered"}:
                    stats["skipped"] += 1
                    continue
                cur = conn.execute(
                    "UPDATE words SET status = ?, status_manual = ?, is_favorite = ? WHERE lemma = ?",
                    (
                        status,
                        1 if row.get("status_manual") else 0,
                        1 if row.get("is_favorite") else 0,
                        str(row["lemma"]),
                    ),
                )
                if cur.rowcount:
                    stats["words"] += 1
                else:
                    stats["skipped"] += 1

            for row in backup_rows["cards"]:
                if not isinstance(row, dict) or not row.get("headword"):
                    stats["skipped"] += 1
                    continue
                cur = conn.execute(
                    "UPDATE cards SET mastery_level = ?, is_favorite = ? WHERE headword = ? AND category = ?",
                    (
                        max(0, min(5, int(row.get("mastery_level") or 0))),
                        1 if row.get("is_favorite") else 0,
                        str(row["headword"]),
                        str(row.get("category") or ""),
                    ),
                )
                if cur.rowcount:
                    stats["cards"] += 1
                else:
                    stats["skipped"] += 1
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return stats


def get_mistake_radar() -> Dict[str, Any]:
    init_db()
    removed_placeholders = ",".join("?" for _ in REMOVED_EXERCISE_TYPES)
    with closing(get_connection()) as conn:
        totals = conn.execute(
            f"""
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN is_correct = 0 THEN 1 ELSE 0 END) AS errors
            FROM error_log
            WHERE exercise_type NOT IN ({removed_placeholders})
            """,
            REMOVED_EXERCISE_TYPES,
        ).fetchone()
        weak_tags = conn.execute(
            f"""
            SELECT grammar_tag,
                   COUNT(*) AS attempts,
                   SUM(CASE WHEN is_correct = 0 THEN 1 ELSE 0 END) AS errors
            FROM error_log
            WHERE grammar_tag != ''
              AND exercise_type NOT IN ({removed_placeholders})
            GROUP BY grammar_tag
            HAVING errors > 0
            ORDER BY errors DESC, attempts DESC
            LIMIT 8
            """,
            REMOVED_EXERCISE_TYPES,
        ).fetchall()
        weak_words = conn.execute(
            f"""
            SELECT word_lemma,
                   COUNT(*) AS attempts,
                   SUM(CASE WHEN is_correct = 0 THEN 1 ELSE 0 END) AS errors
            FROM error_log
            WHERE word_lemma != ''
              AND exercise_type NOT IN ({removed_placeholders})
            GROUP BY word_lemma
            HAVING errors > 0
            ORDER BY errors DESC, attempts DESC
            LIMIT 8
            """,
            REMOVED_EXERCISE_TYPES,
        ).fetchall()
        by_exercise = conn.execute(
            f"""
            SELECT exercise_type,
                   COUNT(*) AS attempts,
                   SUM(CASE WHEN is_correct = 1 THEN 1 ELSE 0 END) AS correct
            FROM error_log
            WHERE exercise_type NOT IN ({removed_placeholders})
            GROUP BY exercise_type
            ORDER BY attempts DESC
            """,
            REMOVED_EXERCISE_TYPES,
        ).fetchall()

    return {
        "total_attempts": totals["total"] or 0,
        "total_errors": totals["errors"] or 0,
        "weak_tags": [dict(r) for r in weak_tags],
        "weak_words": [dict(r) for r in weak_words],
        "by_exercise": [dict(r) for r in by_exercise],
    }


def update_sentence_audio(
    sentence_id: int, audio_de_normal: str, audio_de_slow: str, audio_uk: str
) -> None:
    conn = get_connection()
    with conn:
        conn.execute(
            """
            UPDATE sentences
            SET audio_de_normal = ?, audio_de_slow = ?, audio_uk = ?
            WHERE id = ?
            """,
            (audio_de_normal, audio_de_slow, audio_uk, sentence_id),
        )
    conn.close()


def update_card_status(
    card_id: int,
    mastery_level: Optional[int] = None,
    is_favorite: Optional[int] = None,
) -> bool:
    init_db()
    with closing(get_connection()) as conn, conn:
        exists = conn.execute("SELECT 1 FROM cards WHERE id = ?", (card_id,)).fetchone()
        if not exists:
            return False
        if mastery_level is not None:
            conn.execute(
                "UPDATE cards SET mastery_level = ? WHERE id = ?",
                (mastery_level, card_id),
            )
        if is_favorite is not None:
            conn.execute(
                "UPDATE cards SET is_favorite = ? WHERE id = ?",
                (is_favorite, card_id),
            )
    return True


def get_word_by_id(word_id: int) -> Optional[Dict[str, Any]]:
    with closing(get_connection()) as conn:
        row = conn.execute("SELECT * FROM words WHERE id = ?", (word_id,)).fetchone()
    if not row:
        return None
    item = dict(row)
    try:
        item["morphology"] = json.loads(item.get("morphology_json") or "{}")
    except json.JSONDecodeError:
        item["morphology"] = {}
    return item


def get_all_vocab_lemma_tokens() -> set:
    """Return lowercase single-word tokens from the user's vocabulary for Tatoeba i+1 scoring."""
    with closing(get_connection()) as conn:
        rows = conn.execute("SELECT spoken_lemma, lemma FROM words").fetchall()
    tokens = set()
    for r in rows:
        for raw in (r["spoken_lemma"], r["lemma"]):
            if not raw:
                continue
            for tok in re.findall(r"[A-Za-zÄÖÜäöüß]+", raw):
                low = tok.lower()
                if len(low) >= 4 and low not in {"sich", "eine", "einen", "einem", "einer", "nicht", "oder"}:
                    tokens.add(low)
    return tokens
