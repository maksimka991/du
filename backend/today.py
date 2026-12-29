"""Єдина денна сесія «☀️ Сьогодні»: чесний підрахунок, збалансована порція та прогноз."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from backend import review
from backend.database import get_connection, get_item_progress_map
from backend.exercise_engine import (
    EXERCISE_SHORT_LABELS,
    _build_grammar_full_de,
    _build_item_progress_info,
    _grammar_item_key,
    _parse_zashkvar_target,
    build_context_exercises,
)
from backend.grammar_catalog import GRAMMAR_LABS
from backend.review import get_review_queue
from backend.srs import exercise_group, interval_label, learning_date
from backend.vocab_parser import normalize_lemma


def _parse_iso(value: Any) -> Optional[datetime]:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _day_label(offset: int) -> str:
    if offset == 1:
        return "завтра"
    return f"через {interval_label(offset * 24 * 60)}"


def _collect_state(now: datetime) -> dict[str, Any]:
    now_iso = now.isoformat(timespec="seconds")
    with closing(get_connection()) as conn:
        active_error_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT * FROM item_progress
                WHERE needs_review = 1
                ORDER BY fail_count DESC, last_seen_at DESC
                """
            ).fetchall()
        ]
        hint_rows_all = [
            dict(r)
            for r in conn.execute(
                """
                SELECT * FROM item_progress
                WHERE needs_review = 0 AND resolution_state = 'hint_pending'
                ORDER BY last_seen_at DESC
                """
            ).fetchall()
        ]
        due_rows_all = [
            dict(r)
            for r in conn.execute(
                """
                SELECT * FROM item_progress
                WHERE needs_review = 0
                  AND resolution_state != 'hint_pending'
                  AND next_due_at != ''
                  AND next_due_at <= ?
                ORDER BY next_due_at ASC
                """,
                (now_iso,),
            ).fetchall()
        ]
        due_word_rows = conn.execute(
            """
            SELECT c.headword
            FROM cards AS c
            LEFT JOIN review_state AS r ON r.card_id = c.id
            WHERE EXISTS (SELECT 1 FROM sentences AS s0 WHERE s0.card_id = c.id)
              AND (r.due_at IS NULL OR r.due_at <= ?)
            """,
            (now_iso,),
        ).fetchall()

    due_word_lemmas = {normalize_lemma(r["headword"]) for r in due_word_rows if r["headword"]}
    # Session selection de-duplicates due cards by normalized lemma. Keep the
    # badge/count on the same unit so duplicate imported cards do not inflate it.
    due_word_count = len(due_word_lemmas)

    def _not_due_word(row: dict[str, Any]) -> bool:
        lemma = normalize_lemma(row.get("word_lemma") or "")
        return not lemma or lemma not in due_word_lemmas

    hint_rows = [r for r in hint_rows_all if _not_due_word(r)]
    due_rows = [r for r in due_rows_all if _not_due_word(r)]
    due_ex_rows = hint_rows + due_rows
    hint_pending_count = len(hint_rows)
    active_errors_count = len(active_error_rows)
    # Слово з активною помилкою, яке одночасно є due-карткою, у сесії
    # дедуплікується за лемою — тому в чесному лічильнику рахуємо його один раз.
    error_due_overlap = {
        normalize_lemma(row.get("word_lemma") or "")
        for row in active_error_rows
        if normalize_lemma(row.get("word_lemma") or "") in due_word_lemmas
    }
    actionable_today_count = (
        active_errors_count + due_word_count + len(due_ex_rows) - len(error_due_overlap)
    )

    counts = {
        "active_errors": active_errors_count,
        "hint_pending": hint_pending_count,
        "due_words": due_word_count,
        "due_exercises_and_grammar": len(due_ex_rows),
        "actionable_today": actionable_today_count,
    }
    return {
        "now": now,
        "now_iso": now_iso,
        "active_error_rows": active_error_rows,
        "hint_rows": hint_rows,
        "due_ex_rows": due_ex_rows,
        "due_word_lemmas": due_word_lemmas,
        "due_word_count": due_word_count,
        "counts": counts,
        "actionable_today_count": actionable_today_count,
    }


def get_today_counts(now: Optional[datetime] = None) -> dict[str, Any]:
    state = _collect_state(now or review.utc_now())
    return {
        "counts": state["counts"],
        "actionable_today_count": state["actionable_today_count"],
    }


def _build_forecast(now: datetime) -> dict[str, Any]:
    now_iso = now.isoformat(timespec="seconds")
    today = learning_date(now)
    counts_by_date: dict[Any, int] = {}
    with closing(get_connection()) as conn:
        card_rows = conn.execute(
            "SELECT due_at FROM review_state WHERE due_at > ?",
            (now_iso,),
        ).fetchall()
        item_rows = conn.execute(
            """
            SELECT next_due_at FROM item_progress
            WHERE needs_review = 0
              AND resolution_state != 'hint_pending'
              AND next_due_at != ''
              AND next_due_at > ?
            """,
            (now_iso,),
        ).fetchall()

    for row in list(card_rows) + list(item_rows):
        dt = _parse_iso(row[0])
        if not dt:
            continue
        day = learning_date(dt)
        if today < day <= today + timedelta(days=7):
            counts_by_date[day] = counts_by_date.get(day, 0) + 1

    days = []
    for offset in range(1, 8):
        day = today + timedelta(days=offset)
        days.append(
            {
                "date": day.isoformat(),
                "offset": offset,
                "label": _day_label(offset),
                "count": counts_by_date.get(day, 0),
            }
        )
    return {
        "tomorrow": days[0]["count"],
        "in_2_days": days[1]["count"],
        "this_week": sum(d["count"] for d in days),
        "days": days,
    }


def get_today_count_payload(now: Optional[datetime] = None) -> dict[str, Any]:
    now = now or review.utc_now()
    payload = get_today_counts(now)
    payload["forecast"] = _build_forecast(now)
    return payload


def _workbench_index() -> dict[str, tuple[str, dict[str, Any]]]:
    bundle = build_context_exercises(smart_sort=False)
    index: dict[str, tuple[str, dict[str, Any]]] = {}
    for ex_key, items in (bundle.get("exercises") or {}).items():
        for item in items:
            ikey = item.get("item_key")
            if ikey:
                index[ikey] = (ex_key, item)
    return index


def _grammar_index() -> dict[str, tuple[str, dict[str, Any], dict[str, Any], dict[str, Any]]]:
    index: dict[str, tuple[str, dict[str, Any], dict[str, Any], dict[str, Any]]] = {}
    for slug, mod in GRAMMAR_LABS.items():
        for sub in mod.get("sub_exercises", []):
            for item in sub.get("items", []):
                ikey = _grammar_item_key(slug, sub["slug"], item)
                index[ikey] = (slug, mod, sub, item)
    return index


def _grammar_payload(
    slug: str,
    mod: dict[str, Any],
    sub: dict[str, Any],
    item: dict[str, Any],
    ikey: str,
    progress_map: dict[str, dict[str, Any]],
    now_iso: str,
    source: str,
) -> dict[str, Any]:
    prog = _build_item_progress_info(ikey, progress_map, now_iso)
    payload = {
        **item,
        "item_key": ikey,
        "full_de": _build_grammar_full_de(item),
        "progress": prog,
    }
    return {
        "kind": "grammar",
        "id": f"gr:{ikey}",
        "item_key": ikey,
        "module_slug": slug,
        "sub_slug": sub["slug"],
        "sub_title": sub["title"],
        "module_title": mod["title"],
        "module_icon": mod.get("icon", "📚"),
        "label": f"{mod.get('icon', '📚')} {mod['title']} · {sub['title']}",
        "grammar_tag": sub["title"],
        "item": payload,
        "source": source,
        "progress": prog,
    }


def _resolve_progress_item(
    row: dict[str, Any],
    wb_index: dict[str, tuple[str, dict[str, Any]]],
    gr_index: dict[str, tuple[str, dict[str, Any], dict[str, Any], dict[str, Any]]],
    progress_map: dict[str, dict[str, Any]],
    now_iso: str,
    source: str,
) -> dict[str, Any]:
    ikey = str(row.get("item_key") or "")
    if ikey in wb_index:
        ex_key, item = wb_index[ikey]
        label = EXERCISE_SHORT_LABELS.get(ex_key, ex_key)
        return {
            "kind": "exercise",
            "id": f"ex:{ikey}",
            "item_key": ikey,
            "exercise_key": ex_key,
            "exercise_label": label,
            "label": label,
            "word_lemma": row.get("word_lemma") or item.get("headword") or "",
            "headword": item.get("headword") or row.get("word_lemma") or "",
            "grammar_tag": row.get("grammar_tag") or item.get("grammar_tag") or "",
            "item": item,
            "source": source,
            "progress": item.get("progress") or {},
        }
    if ikey in gr_index:
        slug, mod, sub, item = gr_index[ikey]
        return _grammar_payload(slug, mod, sub, item, ikey, progress_map, now_iso, source)
    target = _parse_zashkvar_target(row)
    return {
        "kind": "link",
        "id": f"link:{ikey}",
        "item_key": ikey,
        "label": target.get("label") or row.get("exercise_type") or "Завдання",
        "word_lemma": row.get("word_lemma") or "",
        "grammar_tag": row.get("grammar_tag") or "",
        "target": target,
        "source": source,
        "progress": {
            "item_key": ikey,
            "status": "failed" if row.get("needs_review") else "due",
            "needs_review": bool(row.get("needs_review")),
            "resolution_state": row.get("resolution_state") or "none",
            "attempts": int(row.get("attempts") or 0),
            "streak": int(row.get("streak") or 0),
            "fail_count": int(row.get("fail_count") or 0),
            "next_due_at": row.get("next_due_at") or "",
        },
    }


def _card_item(
    q: dict[str, Any],
    mode: str,
    source: str,
    label: Optional[str] = None,
) -> dict[str, Any]:
    direction = "uk_to_de" if mode == "uk_to_de" else "de_to_uk"
    default_label = {
        "uk_to_de": "Активне мовлення · UA → DE",
        "audio": "Аудіо · DE → UA",
        "de_to_uk": "Картка · DE → UA",
    }.get(mode, "Картка")
    return {
        "kind": "card",
        "id": f"card:{q['card_id']}:{mode}",
        "card_id": q["card_id"],
        "headword": q.get("headword") or "",
        "spoken_lemma": q.get("spoken_lemma") or "",
        "translation": q.get("translation") or "",
        "mode": mode,
        "direction": direction,
        "mastery_stage": int(q.get("mastery_stage") or 0),
        "due_at": q.get("due_at"),
        "next_intervals": q.get("next_intervals") or {},
        "sentence": q.get("sentence") or {},
        "sentence_index": q.get("sentence_index", 1),
        "sentence_total": q.get("sentence_total", 1),
        "source": source,
        "label": label or default_label,
    }


def _word_exercise_candidates(
    wb_index: dict[str, tuple[str, dict[str, Any]]],
    headword: str,
) -> list[tuple[str, dict[str, Any]]]:
    lemma = normalize_lemma(headword)
    if not lemma:
        return []
    candidates: list[tuple[str, dict[str, Any]]] = []
    for _ikey, (ex_key, item) in wb_index.items():
        item_lemma = normalize_lemma(
            item.get("headword") or item.get("answer_headword") or item.get("word_lemma") or ""
        )
        if item_lemma == lemma:
            candidates.append((ex_key, item))
    return candidates


def _pick_word_exercise(
    wb_index: dict[str, tuple[str, dict[str, Any]]],
    headword: str,
    preferred_keys: tuple[str, ...],
    min_group: int,
) -> Optional[tuple[str, dict[str, Any]]]:
    candidates = _word_exercise_candidates(wb_index, headword)
    if not candidates:
        return None
    for key in preferred_keys:
        for ex_key, item in candidates:
            if ex_key == key:
                return ex_key, item
    ranked = []
    for order, (ex_key, item) in enumerate(candidates):
        group = exercise_group(ex_key)
        if group >= min_group:
            ranked.append((group, order, ex_key, item))
    if not ranked:
        return None
    ranked.sort(key=lambda row: (row[0], row[1]))
    return ranked[0][2], ranked[0][3]


def _exercise_due_word_item(
    q: dict[str, Any],
    stage: int,
    headword: str,
    ex_key: str,
    item: dict[str, Any],
    label_prefix: str,
) -> dict[str, Any]:
    short_label = EXERCISE_SHORT_LABELS.get(ex_key, ex_key)
    return {
        "kind": "exercise",
        "id": f"dueword:{q['card_id']}:{ex_key}",
        "item_key": item["item_key"],
        "exercise_key": ex_key,
        "exercise_label": short_label,
        "label": f"{label_prefix} · {short_label}",
        "word_lemma": headword,
        "headword": headword,
        "translation": q.get("translation") or "",
        "grammar_tag": item.get("grammar_tag") or "",
        "item": item,
        "source": "due_word",
        "card_id": q["card_id"],
        "mastery_stage": stage,
        "next_intervals": q.get("next_intervals") or {},
        "direction": "de_to_uk",
    }


def _build_due_word_item(
    q: dict[str, Any],
    wb_index: dict[str, tuple[str, dict[str, Any]]],
    progress_map: dict[str, dict[str, Any]],
    now_iso: str,
) -> dict[str, Any]:
    stage = int(q.get("mastery_stage") or 0)
    headword = q.get("headword") or ""
    if stage == 1:
        picked = _pick_word_exercise(
            wb_index,
            headword,
            ("cloze_grammar", "cloze_audio", "cloze_collocation", "minimal_pairs"),
            min_group=2,
        )
        if picked:
            ex_key, item = picked
            return _exercise_due_word_item(q, stage, headword, ex_key, item, "Крок 1 → 2")
        # Якщо для слова немає жодної вправи 2-ї групи — беремо активну картку,
        # щоб крок усе одно міг просунутися 1 → 2 (напрямок uk_to_de = група 4).
        return _card_item(q, "uk_to_de", "due_word", label="Крок 1 → 2 · Активна картка")
    if stage == 2:
        picked = _pick_word_exercise(
            wb_index,
            headword,
            ("order_full", "order_clause", "context_remix"),
            min_group=3,
        )
        if picked:
            ex_key, item = picked
            return _exercise_due_word_item(q, stage, headword, ex_key, item, "Крок 2 → 3")
        return _card_item(q, "uk_to_de", "due_word", label="Крок 2 → 3 · Активна картка")
    if stage >= 3:
        label = "Плановий повтор · UA → DE" if stage >= 4 else "Крок 3 → 4 · UA → DE"
        return _card_item(q, "uk_to_de", "due_word", label=label)
    mode = "audio" if int(q.get("card_id") or 0) % 2 == 0 else "de_to_uk"
    return _card_item(q, mode, "due_word", label="Крок 0 → 1 · Впізнавання")


def _pick_new_grammar(
    progress_map: dict[str, dict[str, Any]],
    now_iso: str,
    count: int,
    exclude_keys: set[str],
) -> list[dict[str, Any]]:
    if count <= 0:
        return []
    picked: list[dict[str, Any]] = []
    for slug, mod in GRAMMAR_LABS.items():
        module_new: list[tuple[str, dict[str, Any], dict[str, Any], dict[str, Any], str]] = []
        for sub in mod.get("sub_exercises", []):
            for item in sub.get("items", []):
                ikey = _grammar_item_key(slug, sub["slug"], item)
                if ikey in exclude_keys:
                    continue
                prog = _build_item_progress_info(ikey, progress_map, now_iso)
                if prog["status"] == "new":
                    module_new.append((slug, mod, sub, item, ikey))
        if not module_new:
            continue
        for slug, mod, sub, item, ikey in module_new[: max(0, count - len(picked))]:
            picked.append(
                _grammar_payload(slug, mod, sub, item, ikey, progress_map, now_iso, "new_grammar")
            )
        if len(picked) >= count:
            break
    return picked[:count]


def get_today_session(limit: int = 12, now: Optional[datetime] = None) -> dict[str, Any]:
    limit = max(1, min(30, int(limit or 12)))
    now = now or review.utc_now()
    state = _collect_state(now)
    now_iso = state["now_iso"]
    counts = state["counts"]
    actionable_today_count = state["actionable_today_count"]

    wb_index = _workbench_index()
    gr_index = _grammar_index()
    progress_map = get_item_progress_map()

    selected: list[dict[str, Any]] = []
    used_ids: set[str] = set()
    used_item_keys: set[str] = set()
    selected_lemmas: set[str] = set()

    def add_item(item: Optional[dict[str, Any]]) -> bool:
        if not item:
            return False
        uid = str(item.get("id") or item.get("item_key") or "")
        key = str(item.get("item_key") or item.get("id") or "")
        if not uid or uid in used_ids or (key and key in used_item_keys):
            return False
        used_ids.add(uid)
        if key:
            used_item_keys.add(key)
        lemma = normalize_lemma(item.get("word_lemma") or item.get("headword") or "")
        if lemma:
            selected_lemmas.add(lemma)
        selected.append(item)
        return True

    # 1. Вчорашні/активні помилки та завдання після підказки (до 3 перших кроків)
    priority_rows = [(r, "error") for r in state["active_error_rows"]] + [
        (r, "hint_pending") for r in state["hint_rows"]
    ]
    for row, source in priority_rows[: min(3, limit)]:
        add_item(_resolve_progress_item(row, wb_index, gr_index, progress_map, now_iso, source))

    # 2. Слова, яким настав час за розкладом (тип кроку залежить від mastery_stage)
    due_words = get_review_queue(now=now, limit=None)
    grammar_reserve = min(2, max(1, limit // 5)) if limit >= 5 else 0
    max_words = 5 if limit <= 12 else 8
    word_slots = min(max_words, max(0, limit - len(selected) - grammar_reserve))
    for q in due_words:
        if word_slots <= 0:
            break
        if normalize_lemma(q.get("headword") or "") in selected_lemmas:
            continue
        if add_item(_build_due_word_item(q, wb_index, progress_map, now_iso)):
            word_slots -= 1

    # 3. Прострочені вправи / граматика (без дублювання слів, які вже в сесії)
    grammar_due: list[dict[str, Any]] = []
    workbench_due: list[dict[str, Any]] = []
    for row in state["due_ex_rows"]:
        ikey = str(row.get("item_key") or "")
        if ikey in used_item_keys:
            continue
        if ikey.startswith("grammar:"):
            grammar_due.append(row)
        else:
            workbench_due.append(row)

    grammar_selected = 0
    for row in grammar_due:
        if grammar_selected >= grammar_reserve or len(selected) >= limit:
            break
        source = "hint_pending" if row.get("resolution_state") == "hint_pending" else "due_exercise"
        if add_item(_resolve_progress_item(row, wb_index, gr_index, progress_map, now_iso, source)):
            grammar_selected += 1

    for row in workbench_due:
        if len(selected) >= limit:
            break
        source = "hint_pending" if row.get("resolution_state") == "hint_pending" else "due_exercise"
        add_item(_resolve_progress_item(row, wb_index, gr_index, progress_map, now_iso, source))

    for row in grammar_due:
        if len(selected) >= limit:
            break
        source = "hint_pending" if row.get("resolution_state") == "hint_pending" else "due_exercise"
        if add_item(_resolve_progress_item(row, wb_index, gr_index, progress_map, now_iso, source)):
            grammar_selected += 1

    # 4. 1–2 нові завдання з поточної теми Граматики, якщо прострочених не вистачило
    if grammar_selected < grammar_reserve and len(selected) < limit:
        new_needed = min(grammar_reserve - grammar_selected, limit - len(selected))
        for item in _pick_new_grammar(progress_map, now_iso, new_needed, used_item_keys):
            add_item(item)

    # Якщо залишилися слоти — додаємо ще прострочені слова
    for q in due_words:
        if len(selected) >= limit:
            break
        if normalize_lemma(q.get("headword") or "") in selected_lemmas:
            continue
        add_item(_build_due_word_item(q, wb_index, progress_map, now_iso))

    actionable_selected = sum(1 for it in selected if it.get("source") != "new_grammar")
    remaining_after_portion = max(0, actionable_today_count - actionable_selected)
    estimated_minutes = max(1, round(len(selected) * 0.8)) if selected else 0

    return {
        "generated_at": now_iso,
        "limit": limit,
        "actionable_today_count": actionable_today_count,
        "counts": counts,
        "backlog_total": actionable_today_count,
        "remaining_after_portion": remaining_after_portion,
        "estimated_minutes": estimated_minutes,
        "items": selected,
        "forecast": _build_forecast(now),
    }
