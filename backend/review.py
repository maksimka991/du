import json
from contextlib import closing
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from backend.database import get_connection
from backend.srs import (
    DAY_MINUTES,
    direction_group,
    hard_interval,
    interval_label,
    learning_day_str,
    next_review_label,
    review_good_interval,
    step_after_success,
    step_back_on_error,
)
from backend.vocab_parser import clean_spoken_lemma, normalize_lemma

Rating = Literal["again", "hard", "good"]
DAY = DAY_MINUTES


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _format_interval_label(minutes: int) -> str:
    return interval_label(minutes)


def get_review_queue(
    direction: Optional[str] = None,
    now: Optional[datetime] = None,
    limit: Optional[int] = 50,
) -> list[dict]:
    """
    Повертає чергу карток на повторення, ротуючи всі рівні речень картки
    (просте -> середнє -> складніше) залежно від кількості попередніх повторень цієї картки.
    """
    now = now or utc_now()
    today = learning_day_str(now)
    limit_sql = f"LIMIT {int(limit)}" if limit is not None and int(limit) > 0 else ""
    with closing(get_connection()) as conn:
        due_cards = conn.execute(
            f"""
            SELECT c.id AS card_id,
                   c.headword AS card_headword,
                   c.translation AS card_translation,
                   r.due_at,
                   COALESCE(r.interval_minutes, 0) AS interval_minutes,
                   COALESCE(r.recall_streak, 0) AS recall_streak,
                   COALESCE(r.mastery_stage, 0) AS mastery_stage,
                   COALESCE(r.last_stage_advance_day, '') AS last_stage_advance_day,
                   COALESCE(r.preferred_direction, 'de_to_uk') AS preferred_direction,
                   (SELECT COUNT(*) FROM review_history AS rh WHERE rh.card_id = c.id) AS rev_count
            FROM cards AS c
            LEFT JOIN review_state AS r ON r.card_id = c.id
            WHERE EXISTS (SELECT 1 FROM sentences AS s0 WHERE s0.card_id = c.id)
              AND (r.due_at IS NULL OR r.due_at <= ?)
            ORDER BY r.due_at IS NULL, r.due_at, c.id
            {limit_sql}
            """,
            (now.isoformat(),),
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
            stage = int(card["mastery_stage"] or 0)
            last_day = str(card["last_stage_advance_day"] or "")
            dir_ = direction or str(card["preferred_direction"] or "de_to_uk")
            # Якщо напрямок не вказано явно, звичайна оцінка «Згадав» рухає
            # єдиний розклад слова (1д → 3д → 7д → 14д → 30д → 60д).
            act_group = direction_group(dir_) if direction else 4
            _, good_minutes, _, _ = step_after_success(
                stage, prev_interval, last_day, act_group, today
            )
            hard_minutes = hard_interval(stage)

            queue.append(
                {
                    "card_id": card["card_id"],
                    "headword": card["card_headword"],
                    "spoken_lemma": clean_spoken_lemma(card["card_headword"]),
                    "translation": card["card_translation"],
                    "due_at": card["due_at"],
                    "recall_streak": prev_streak,
                    "interval_minutes": prev_interval,
                    "mastery_stage": stage,
                    "direction": dir_,
                    "next_intervals": {
                        "again": {"minutes": 10, "label": _format_interval_label(10)},
                        "hard": {"minutes": hard_minutes, "label": _format_interval_label(hard_minutes)},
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


def record_review(
    card_id: int,
    rating: Rating,
    direction: Optional[str] = None,
    allow_early: bool = False,
) -> dict:
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        now = utc_now()
        today = learning_day_str(now)
        card_row = conn.execute(
            "SELECT headword FROM cards WHERE id = ? AND EXISTS (SELECT 1 FROM sentences WHERE card_id = cards.id LIMIT 1)",
            (card_id,),
        ).fetchone()
        if not card_row:
            raise LookupError("Картка для повторення відсутня.")

        previous = conn.execute("SELECT * FROM review_state WHERE card_id = ?", (card_id,)).fetchone()
        if not allow_early and previous and previous["due_at"] > now.isoformat():
            raise ValueError("Цю картку вже оцінено. Оновіть чергу.")

        prev_stage = int(previous["mastery_stage"] or 0) if previous else 0
        prev_interval = int(previous["interval_minutes"] or 0) if previous else 0
        prev_streak = int(previous["recall_streak"] or 0) if previous else 0
        prev_last_day = str(previous["last_stage_advance_day"] or "") if previous else ""
        explicit_direction = direction is not None
        dir_ = direction or (str(previous["preferred_direction"] or "de_to_uk") if previous else "de_to_uk")
        norm_l = normalize_lemma(card_row["headword"])
        has_active_error = (
            conn.execute(
                "SELECT 1 FROM item_progress WHERE word_lemma = ? AND needs_review = 1 LIMIT 1",
                (norm_l,),
            ).fetchone()
            is not None
        )

        if rating == "again":
            minutes = 10
            streak = 0
            new_stage = step_back_on_error(prev_stage)
            last_day = prev_last_day
            pref_dir = dir_
        elif rating == "hard":
            minutes = hard_interval(prev_stage)
            streak = prev_streak
            new_stage = prev_stage
            last_day = prev_last_day
            pref_dir = dir_
        else:
            act_group = direction_group(dir_) if explicit_direction else 4
            new_stage, minutes, advanced, new_day = step_after_success(
                prev_stage,
                prev_interval,
                prev_last_day,
                act_group,
                today,
                has_active_error=has_active_error,
            )
            streak = prev_streak + 1
            last_day = new_day
            pref_dir = "uk_to_de" if (new_stage >= 3 or direction == "uk_to_de") else "de_to_uk"

        due_at = (now + timedelta(minutes=minutes)).isoformat()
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
            (card_id, due_at, minutes, streak, new_stage, last_day, pref_dir),
        )
        conn.execute(
            "INSERT INTO review_history (card_id, rating, reviewed_at, due_at) VALUES (?, ?, ?, ?)",
            (card_id, rating, now.isoformat(), due_at),
        )
        # Єдине джерело істини: status слова відповідає mastery_stage (крім ручного)
        conn.execute(
            """
            UPDATE words
            SET status = CASE WHEN ? >= 4 THEN 'mastered' ELSE 'learning' END
            WHERE lemma = ? AND status_manual = 0 AND status != 'backlog'
            """,
            (new_stage, norm_l),
        )
    return {
        "card_id": card_id,
        "due_at": due_at,
        "interval_minutes": minutes,
        "recall_streak": streak,
        "mastery_stage": new_stage,
        "direction": pref_dir,
        "next_review_label": next_review_label(minutes),
    }
