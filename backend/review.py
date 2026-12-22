import json
from contextlib import closing
from datetime import datetime, timedelta, timezone
from typing import Literal

from backend.database import get_connection
from backend.vocab_parser import clean_spoken_lemma, normalize_lemma

Rating = Literal["again", "hard", "good"]
DAY = 24 * 60


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _format_interval_label(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes} хв"
    days = round(minutes / DAY)
    if days == 1:
        return "1 день"
    if 2 <= days <= 4:
        return f"{days} дні"
    return f"{days} днів"


def get_review_queue() -> list[dict]:
    """
    Повертає чергу карток на повторення, ротуючи всі рівні речень картки
    (просте -> середнє -> складніше) залежно від кількості попередніх повторень цієї картки.
    """
    with closing(get_connection()) as conn:
        due_cards = conn.execute(
            """
            SELECT c.id AS card_id,
                   c.headword AS card_headword,
                   c.translation AS card_translation,
                   r.due_at,
                   COALESCE(r.interval_minutes, 0) AS interval_minutes,
                   COALESCE(r.recall_streak, 0) AS recall_streak,
                   (SELECT COUNT(*) FROM review_history AS rh WHERE rh.card_id = c.id) AS rev_count
            FROM cards AS c
            LEFT JOIN review_state AS r ON r.card_id = c.id
            WHERE EXISTS (SELECT 1 FROM sentences AS s0 WHERE s0.card_id = c.id)
              AND (r.due_at IS NULL OR r.due_at <= ?)
            ORDER BY r.due_at IS NULL, r.due_at, c.id
            LIMIT 50
            """,
            (utc_now().isoformat(),),
        ).fetchall()

        if not due_cards:
            return []

        card_ids = [c["card_id"] for c in due_cards]
        placeholders = ",".join("?" for _ in card_ids)
        all_sents = conn.execute(
            f"SELECT * FROM sentences WHERE card_id IN ({placeholders}) ORDER BY card_id, sort_order, id",
            card_ids,
        ).fetchall()
        sents_by_card: dict[int, list] = {}
        for s in all_sents:
            sents_by_card.setdefault(s["card_id"], []).append(s)

        queue = []
        for card in due_cards:
            sents = sents_by_card.get(card["card_id"]) or []
            if not sents:
                continue
            chosen = dict(sents[card["rev_count"] % len(sents)])
            for field in ("grammar_tags", "complexity_notes", "tokens"):
                chosen[field] = json.loads(chosen.pop(f"{field}_json"))

            prev_streak = card["recall_streak"] or 0
            prev_interval = card["interval_minutes"] or 0
            good_minutes = min(prev_interval * 2, 30 * DAY) if prev_streak else 3 * DAY

            queue.append(
                {
                    "card_id": card["card_id"],
                    "headword": card["card_headword"],
                    "spoken_lemma": clean_spoken_lemma(card["card_headword"]),
                    "translation": card["card_translation"],
                    "due_at": card["due_at"],
                    "recall_streak": prev_streak,
                    "interval_minutes": prev_interval,
                    "next_intervals": {
                        "again": {"minutes": 10, "label": _format_interval_label(10)},
                        "hard": {"minutes": DAY, "label": _format_interval_label(DAY)},
                        "good": {"minutes": good_minutes, "label": _format_interval_label(good_minutes)},
                    },
                    "sentence_index": (card["rev_count"] % len(sents)) + 1,
                    "sentence_total": len(sents),
                    "sentence": chosen,
                }
            )
    return queue


def get_review_due_count() -> int:
    with closing(get_connection()) as conn:
        row = conn.execute(
            """
            SELECT COUNT(*) FROM cards AS c
            LEFT JOIN review_state AS r ON r.card_id = c.id
            WHERE EXISTS (SELECT 1 FROM sentences AS s0 WHERE s0.card_id = c.id)
              AND (r.due_at IS NULL OR r.due_at <= ?)
            """,
            (utc_now().isoformat(),),
        ).fetchone()
    return int(row[0] or 0)


def record_review(card_id: int, rating: Rating) -> dict:
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        now = utc_now()
        card_row = conn.execute(
            "SELECT headword FROM cards WHERE id = ? AND EXISTS (SELECT 1 FROM sentences WHERE card_id = cards.id LIMIT 1)",
            (card_id,),
        ).fetchone()
        if not card_row:
            raise LookupError("Картка для повторення відсутня.")

        previous = conn.execute("SELECT * FROM review_state WHERE card_id = ?", (card_id,)).fetchone()
        if previous and previous["due_at"] > now.isoformat():
            raise ValueError("Цю картку вже оцінено. Оновіть чергу.")

        minutes = {"again": 10, "hard": DAY, "good": 3 * DAY}[rating]
        streak = 0
        if rating == "good":
            streak = 1
            if previous and previous["recall_streak"]:
                streak += previous["recall_streak"]
                minutes = min(previous["interval_minutes"] * 2, 30 * DAY)
        due_at = (now + timedelta(minutes=minutes)).isoformat()
        conn.execute(
            """
            INSERT INTO review_state (card_id, due_at, interval_minutes, recall_streak)
            VALUES (?, ?, ?, ?)
            ON CONFLICT (card_id) DO UPDATE SET due_at = excluded.due_at,
                interval_minutes = excluded.interval_minutes, recall_streak = excluded.recall_streak
            """,
            (card_id, due_at, minutes, streak),
        )
        conn.execute(
            "INSERT INTO review_history (card_id, rating, reviewed_at, due_at) VALUES (?, ?, ?, ?)",
            (card_id, rating, now.isoformat(), due_at),
        )
        # Синхронізуємо статус слова в words наживо (якщо статус не зафіксовано вручну)
        norm_l = normalize_lemma(card_row["headword"])
        has_zashkvar = bool(
            conn.execute(
                "SELECT 1 FROM item_progress WHERE word_lemma = ? AND needs_review = 1 LIMIT 1",
                (norm_l,),
            ).fetchone()
        )
        if rating in ("again", "hard") or has_zashkvar:
            conn.execute(
                "UPDATE words SET status = 'learning' WHERE lemma = ? AND status_manual = 0 AND status != 'backlog'",
                (norm_l,),
            )
    return {"card_id": card_id, "due_at": due_at, "interval_minutes": minutes, "recall_streak": streak}
