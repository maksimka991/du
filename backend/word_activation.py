"""Активація слів зі словника у справжні картки з реченнями (Фаза 2)."""

from __future__ import annotations

import json
import re
import time
from contextlib import closing
from datetime import datetime, timezone
from typing import Any, Optional

from backend.database import (
    get_all_vocab_lemma_tokens,
    get_connection,
    get_word_by_id,
    init_db,
    sync_master_vocabulary,
)
from backend.pack import normalize_sentence_level
from backend.tatoeba_service import get_tatoeba_status, search_tatoeba
from backend.translate_service import fill_missing_uk_translations
from backend.vocab_parser import clean_spoken_lemma, normalize_lemma

SOLUTION_PACK_CATEGORY = "📖 Із мого словника"
WORD_TOKEN_RE = re.compile(r"[A-Za-zÄÖÜäöüß\-]+")
SEPARABLE_PREFIXES = (
    "zusammen", "zurück", "weiter", "vorbei", "heraus", "herein", "hinaus", "hinein",
    "teil", "fern", "fest", "nach", "weg", "los", "mit", "vor", "aus", "ein", "auf",
    "her", "hin", "ab", "an", "zu",
)


class ActivationNeedsDraft(ValueError):
    """Автоматично активувати не вдалося — потрібно підтвердити речення у чернетці."""


def _word_public(word: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": word["id"],
        "lemma": word["lemma"],
        "display_headword": word["display_headword"],
        "spoken_lemma": word["spoken_lemma"],
        "translation": word["translation"],
        "pos": word["pos"],
        "gender": word.get("gender") or "",
        "status": word["status"],
        "status_manual": int(word.get("status_manual") or 0),
    }


def _match_meta_for_word(word: dict[str, Any]) -> tuple[str, list[str], Optional[str]]:
    spoken = word.get("spoken_lemma") or word.get("lemma") or ""
    morph = word.get("morphology") or {}
    if isinstance(morph, str):
        try:
            morph = json.loads(morph)
        except Exception:
            morph = {}
    extra_forms: list[str] = []
    for key in ("praesens_er", "praeteritum", "perfekt", "plural"):
        val = str(morph.get(key) or "").strip()
        if val:
            extra_forms.append(val)
    plural = str(word.get("plural") or "").strip()
    if plural and len(plural) >= 3 and not plural.startswith("-") and plural not in extra_forms:
        extra_forms.append(plural)
    prep = morph.get("preposition")
    return spoken, extra_forms, str(prep).lower() if prep else None


def _find_existing_card(word: dict[str, Any]) -> Optional[int]:
    target = normalize_lemma(word.get("headword") or word.get("display_headword") or word.get("lemma") or "")
    if not target:
        return None
    with closing(get_connection()) as conn:
        rows = conn.execute(
            "SELECT id, headword FROM cards ORDER BY id ASC"
        ).fetchall()
    for row in rows:
        if normalize_lemma(row["headword"]) == target:
            return int(row["id"])
    return None


def _pick_diverse_sentences(results: list[dict[str, Any]], limit: int = 3) -> list[dict[str, Any]]:
    unique: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in results:
        de = (item.get("de") or "").strip()
        if not de:
            continue
        norm = de.casefold()
        if norm in seen:
            continue
        seen.add(norm)
        unique.append(item)
    if not unique:
        return []
    # Ранжування суто за частотністю/якістю німецької фрази (без перекосу в бік наявності UK)
    ordered = sorted(
        unique,
        key=lambda r: (float(r.get("score") or 0), int(r.get("popularity") or 0)),
        reverse=True,
    )
    buckets = [(0, 7), (8, 10), (11, 999)]
    picked: list[dict[str, Any]] = []
    used_de: set[str] = set()
    for lo, hi in buckets:
        cand = next(
            (
                r
                for r in ordered
                if lo <= int(r.get("word_count") or 0) <= hi
                and (r.get("de") or "").casefold() not in used_de
            ),
            None,
        )
        if cand:
            picked.append(cand)
            used_de.add((cand.get("de") or "").casefold())
    for r in ordered:
        if len(picked) >= limit:
            break
        if (r.get("de") or "").casefold() not in used_de:
            picked.append(r)
            used_de.add((r.get("de") or "").casefold())
    return picked[:limit]


def _sentence_payload(item: dict[str, Any]) -> dict[str, Any]:
    uk = (item.get("uk") or "").strip()
    return {
        "de": (item.get("de") or "").strip(),
        "uk": uk,
        "uk_source": item.get("uk_source") or ("tatoeba" if uk else ""),
        "en": (item.get("en") or "").strip(),
        "level": item.get("level") or "A2",
        "popularity": int(item.get("popularity") or 0),
        "word_count": int(item.get("word_count") or 0),
        "overlap_words": item.get("overlap_words") or [],
    }


def _tatoeba_candidates(word: dict[str, Any], limit: int = 20) -> tuple[bool, list[dict[str, Any]]]:
    status = get_tatoeba_status()
    if not status.get("ready"):
        return False, []
    spoken, extra_forms, prep = _match_meta_for_word(word)
    res = search_tatoeba(
        spoken or word.get("lemma") or "",
        max_level="B1",
        limit=limit,
        uk_only=False,
        extra_forms=extra_forms,
        preposition=prep,
        user_vocab_lemmas=get_all_vocab_lemma_tokens(),
    )
    return True, list(res.get("results") or [])


def get_word_activate_draft(word_id: int, *, auto_translate: bool = True) -> Optional[dict[str, Any]]:
    init_db()
    word = get_word_by_id(word_id)
    if not word:
        return None
    ready, results = _tatoeba_candidates(word, limit=24)
    with_uk = [r for r in results if (r.get("uk") or "").strip()]
    existing_card_id = _find_existing_card(word)
    if ready and results:
        picked = [_sentence_payload(x) for x in _pick_diverse_sentences(results, 3)]
        sentences = fill_missing_uk_translations(picked) if auto_translate else picked
        all_have_uk = len(sentences) >= 3 and all((s.get("uk") or "").strip() for s in sentences)
        mode = "auto" if all_have_uk else "draft"
    else:
        sentences = []
        mode = "draft"
    return {
        "word": _word_public(word),
        "mode": mode,
        "tatoeba_ready": ready,
        "auto_available": mode == "auto",
        "uk_ready_count": len(with_uk),
        "auto_translated_count": sum(1 for s in sentences if s.get("uk_auto_translated")),
        "sentences": sentences,
        "existing_card_id": existing_card_id,
        "already_active": existing_card_id is not None,
    }


def _build_focus_forms(word: dict[str, Any]) -> set[str]:
    spoken, extra_forms, _ = _match_meta_for_word(word)
    forms: set[str] = set()
    skip = {
        "der", "die", "das", "ein", "eine", "einen", "einem", "einer", "sich",
        "ich", "du", "er", "sie", "es", "wir", "ihr", "man",
        "jemanden", "jemandem", "jemand", "etwas", "jdn", "jdm", "etw",
        "hat", "haben", "ist", "sind", "war", "waren", "wird", "werden", "wurde",
        "zu", "zum", "zur", "in", "im", "am", "an", "auf", "aus", "bei", "beim", "mit", "nach",
        "von", "vom", "für", "über", "um", "vor", "dem", "den", "des", "als",
    }
    sources = [spoken, word.get("lemma") or "", *extra_forms]
    for src in sources:
        text = re.sub(r"\[[^\]]*\]", "", str(src or ""))
        text = clean_spoken_lemma(text)
        for tok in WORD_TOKEN_RE.findall(text):
            low = tok.lower()
            if len(low) < 3 or low in skip:
                continue
            forms.add(low)
            if low.endswith("en") and len(low) >= 5:
                forms.add(low[:-2])
                forms.add(low[:-1])
            elif len(low) >= 5:
                forms.add(low[: max(4, len(low) - 2)])
    return forms


def _token_matches_forms(tok_low: str, forms: set[str]) -> bool:
    if tok_low in forms:
        return True
    if len(tok_low) < 4:
        return False
    for term in forms:
        if len(term) >= 4 and (tok_low.startswith(term) or (term.startswith(tok_low) and len(term) >= 5)):
            return True
    return False


def _build_word_lookup(conn) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, lemma, spoken_lemma, pos, gender, translation, morphology_json, popup_json FROM words"
    ).fetchall()
    by_form: dict[str, dict[str, Any]] = {}
    for wr in rows:
        item = dict(wr)
        bare = re.sub(r"^(der|die|das)\s+", "", item["spoken_lemma"] or "", flags=re.IGNORECASE).strip()
        if len(bare) >= 3:
            by_form.setdefault(bare.lower(), item)
        if len(item["lemma"]) >= 3:
            by_form.setdefault(item["lemma"].lower(), item)
        try:
            morph = json.loads(item.get("morphology_json") or "{}")
        except Exception:
            morph = {}
        for mkey in ("praesens_er", "praeteritum", "perfekt", "plural"):
            mval = str(morph.get(mkey) or "").strip()
            if not mval:
                continue
            mtoks = WORD_TOKEN_RE.findall(mval)
            if mtoks:
                cand = mtoks[-1].lower()
                if len(cand) >= 3 and cand not in {"hat", "ist", "sich", "der", "die", "das"}:
                    by_form.setdefault(cand, item)
    return by_form


def _popup_for_row(row: dict[str, Any]) -> dict[str, Any]:
    raw = row.get("popup_json")
    if raw and raw != "{}":
        try:
            popup = json.loads(raw)
            if popup:
                return popup
        except Exception:
            pass
    mpos = row.get("pos") or "adv"
    spoken = row.get("spoken_lemma") or row.get("lemma") or ""
    if mpos == "noun":
        return {
            "type": "noun",
            "singular_nom": spoken,
            "plural_nom": "—",
            "title": f"{spoken} — {row.get('translation', '')}",
            "explanation": row.get("translation", ""),
        }
    if mpos == "verb":
        return {
            "type": "verb",
            "infinitive": spoken,
            "praesens": "",
            "praeteritum": "",
            "perfekt": "",
            "title": f"{spoken} — {row.get('translation', '')}",
        }
    return {
        "type": "conj",
        "word": spoken,
        "translation": row.get("translation", ""),
        "title": f"{spoken} — {row.get('translation', '')}",
        "explanation": row.get("translation", ""),
    }


def _pos_tag_for_row(row: dict[str, Any]) -> str:
    mpos = row.get("pos") or "adv"
    if mpos == "noun":
        return f"noun_{row.get('gender') or 'm'}"
    if mpos == "verb":
        return "verb"
    if mpos in {"connector", "question"}:
        return "conj"
    return mpos


def _extract_separable_parts(word: dict[str, Any]) -> tuple[str, set[str]]:
    """Для відокремлюваного дієслова (напр. aufstehen) повертає (prefix, stem_forms)."""
    spoken, extra_forms, _ = _match_meta_for_word(word)
    raw = re.sub(r"\[[^\]]*\]", "", str(spoken or word.get("lemma") or ""))
    raw = clean_spoken_lemma(raw)
    toks = [t.lower() for t in WORD_TOKEN_RE.findall(raw) if t.lower() not in {"sich", "s"}]
    if not toks:
        return "", set()
    base = toks[0]
    if not (base.endswith("en") or base.endswith("n")) or len(base) < 6:
        return "", set()
    for pref in SEPARABLE_PREFIXES:
        if base.startswith(pref) and len(base) - len(pref) >= 4:
            rest = base[len(pref):]
            stems: set[str] = {rest}
            if rest.endswith("en") and len(rest) >= 5:
                stems.add(rest[:-2])
                stems.add(rest[:-1])
            elif rest.endswith("n") and len(rest) >= 4:
                stems.add(rest[:-1])
            for ef in extra_forms:
                ef_clean = re.sub(r"\[[^\]]*\]", "", str(ef or ""))
                for et in WORD_TOKEN_RE.findall(ef_clean):
                    el = et.lower()
                    if el == pref or len(el) < 3 or el in {"hat", "ist", "sich", "er", "sie", "es", "du"}:
                        continue
                    stems.add(el)
                    if len(el) >= 5:
                        stems.add(el[: max(4, len(el) - 1)])
            return pref, stems
    return "", set()


def _tokenize_for_word_sentence(conn, de_text: str, focus_word: dict[str, Any]) -> list[dict[str, Any]]:
    by_form = _build_word_lookup(conn)
    focus_forms = _build_focus_forms(focus_word)
    focus_row = dict(focus_word)
    focus_row["popup_json"] = focus_word.get("popup_json") or focus_word.get("popup") or ""
    sent_tokens = WORD_TOKEN_RE.findall(de_text)
    lower_sent = [t.lower() for t in sent_tokens]

    # Перевіряємо відокремлюване дієслово в рамці: напр. «Ich stehe jeden Tag früh auf.»
    sep_prefix, sep_stems = _extract_separable_parts(focus_word)
    sep_stem_indices: set[int] = set()
    sep_prefix_idx: Optional[int] = None
    if sep_prefix and sep_stems and sep_prefix in lower_sent:
        candidate_stems = {
            idx for idx, low in enumerate(lower_sent)
            if low != sep_prefix and _token_matches_forms(low, sep_stems)
        }
        if candidate_stems:
            sep_stem_indices = candidate_stems
            # Беремо останнє входження відокремлюваного префікса в реченні (позиція рамки в кінці)
            sep_prefix_idx = len(lower_sent) - 1 - lower_sent[::-1].index(sep_prefix)

    tokens: list[dict[str, Any]] = []
    for idx, token_str in enumerate(sent_tokens):
        low = token_str.lower()
        is_sep_part = idx in sep_stem_indices or (sep_prefix_idx is not None and idx == sep_prefix_idx)
        if is_sep_part:
            row = focus_row
        else:
            row = by_form.get(low)
            if row is None and _token_matches_forms(low, focus_forms):
                row = focus_row
        if row is None:
            continue
        tok_payload: dict[str, Any] = {
            "word": token_str,
            "lemma": row.get("lemma") or low,
            "pos": _pos_tag_for_row(row),
            "context_role": f"Слово з твого словника: {row.get('translation', '')}",
            "popup": _popup_for_row(row),
        }
        if is_sep_part:
            tok_payload["frame_id"] = "sep_1"
        tokens.append(tok_payload)
    # ЖОДНОГО фальшивого фолбека на shown[0]: якщо цільового слова немає в реченні,
    # не приписуємо його лему першому випадковому слову (напр. «Ich»).
    return tokens


def _validate_explicit_sentences(sentences: list[dict[str, Any]]) -> list[dict[str, str]]:
    cleaned: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in sentences:
        if isinstance(item, dict):
            de = str(item.get("de") or "").strip()
            uk = str(item.get("uk") or "").strip()
            level = str(item.get("level") or "A2").strip() or "A2"
            uk_source = str(item.get("uk_source") or "manual").strip() or "manual"
        else:
            de, uk, level, uk_source = "", "", "A2", "manual"
        if not de or not uk:
            continue
        level = normalize_sentence_level(level)
        if uk_source not in {"tatoeba", "auto", "manual", "pack"}:
            uk_source = "manual"
        key = de.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append({"de": de, "uk": uk, "level": level, "uk_source": uk_source})
        if len(cleaned) >= 10:
            break
    if not cleaned:
        raise ValueError("Додайте хоча б одне німецьке речення з українським перекладом.")
    return cleaned


def activate_word(
    word_id: int,
    sentences: Optional[list[dict[str, Any]]] = None,
    generate_tts: bool = True,
    sync_vocab: bool = True,
) -> dict[str, Any]:
    init_db()
    word = get_word_by_id(word_id)
    if not word:
        raise LookupError("Слово не знайдено.")

    existing_id = _find_existing_card(word)
    if existing_id is not None:
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with closing(get_connection()) as conn, conn:
            conn.execute(
                """
                INSERT INTO review_state (
                    card_id, due_at, interval_minutes, recall_streak,
                    mastery_stage, last_stage_advance_day, preferred_direction
                ) VALUES (?, ?, 0, 0, 0, '', 'de_to_uk')
                ON CONFLICT(card_id) DO NOTHING
                """,
                (existing_id, now_iso),
            )
            conn.execute(
                "UPDATE words SET status = 'learning', status_manual = 0 WHERE id = ?",
                (word_id,),
            )
        return {
            "ok": True,
            "card_id": existing_id,
            "already_active": True,
            "sentence_ids": [],
            "word_lemma": word["lemma"],
            "tts_pending": False,
        }

    if sentences:
        chosen = _validate_explicit_sentences(sentences)
    else:
        draft = get_word_activate_draft(word_id) or {}
        if draft.get("mode") != "auto" or len(draft.get("sentences") or []) < 3:
            raise ActivationNeedsDraft(
                "У Tatoeba бракує готових пар DE + UK. Відкрийте чернетку речень і підтвердьте переклад."
            )
        chosen = _validate_explicit_sentences(draft["sentences"])
        if len(chosen) < 3:
            raise ActivationNeedsDraft("Потрібно 3 речення з перекладом для миттєвого старту.")

    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat(timespec="seconds")
    category = SOLUTION_PACK_CATEGORY
    headword = (word.get("display_headword") or word.get("lemma") or "").strip()
    sentence_ids: list[int] = []

    with closing(get_connection()) as conn, conn:
        pack_row = conn.execute(
            "SELECT id FROM packs WHERE pack_title = ? AND category = ?",
            (category, category),
        ).fetchone()
        if pack_row:
            pack_id = pack_row["id"]
        else:
            pack_id = conn.execute(
                "INSERT INTO packs (pack_title, category, pack_type, description, created_at) VALUES (?, ?, 'word_list', 'Слова зі словника, підібрані для активного навчання', ?)",
                (category, category, now_iso),
            ).lastrowid

        card_id = conn.execute(
            """
            INSERT INTO cards (
                pack_id, headword, translation, category, pack_type,
                part_of_speech, gender, plural, mastery_level, has_focus_word, created_at
            ) VALUES (?, ?, ?, ?, 'word_list', ?, ?, ?, 0, 1, ?)
            """,
            (
                pack_id,
                headword,
                word.get("translation") or "",
                category,
                word.get("pos") or "",
                word.get("gender") or "",
                word.get("plural") or "",
                now_iso,
            ),
        ).lastrowid

        for idx, item in enumerate(chosen, start=1):
            tokens = _tokenize_for_word_sentence(conn, item["de"], word)
            notes = [
                f"Автоматично підібрано для слова «{headword}» зі словника.",
            ]
            sid = conn.execute(
                """
                INSERT INTO sentences (
                    card_id, level, de, uk, uk_source, source,
                    grammar_tags_json, complexity_notes_json, tokens_json, sort_order
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    card_id,
                    item.get("level") or "A2",
                    item["de"],
                    item["uk"],
                    item.get("uk_source") or "manual",
                    "📖 Слово зі словника",
                    json.dumps(["Слово зі словника"], ensure_ascii=False),
                    json.dumps(notes, ensure_ascii=False),
                    json.dumps(tokens, ensure_ascii=False),
                    idx,
                ),
            ).lastrowid
            sentence_ids.append(int(sid))

        conn.execute(
            """
            INSERT INTO review_state (
                card_id, due_at, interval_minutes, recall_streak,
                mastery_stage, last_stage_advance_day, preferred_direction
            ) VALUES (?, ?, 0, 0, 0, '', 'de_to_uk')
            """,
            (card_id, now_iso),
        )
        conn.execute(
            "UPDATE words SET status = 'learning', status_manual = 0 WHERE id = ?",
            (word_id,),
        )

    if sync_vocab:
        sync_master_vocabulary()
    return {
        "ok": True,
        "card_id": int(card_id),
        "already_active": False,
        "sentence_ids": sentence_ids,
        "word_lemma": word["lemma"],
        "sentences_count": len(sentence_ids),
        "auto_translated_count": sum(1 for s in chosen if s.get("uk_source") == "auto"),
        "tts_pending": bool(generate_tts and sentence_ids),
    }


def activate_batch(
    limit: int = 5,
    generate_tts: bool = True,
    max_scan: int = 0,
    max_translate_budget_sec: float = 12.0,
) -> dict[str, Any]:
    init_db()
    safe_limit = max(1, min(int(limit or 5), 10))
    status = get_tatoeba_status()
    if not status.get("ready"):
        return {
            "ok": True,
            "activated": [],
            "activated_count": 0,
            "message": "Офлайн-база Tatoeba ще не збудована — автоматичний підбір 5 слів недоступний.",
        }
    query = """
        SELECT id, lemma, display_headword FROM words
        WHERE status = 'backlog' AND status_manual = 0
        ORDER BY lesson_date DESC, id ASC
    """
    params: tuple[Any, ...] = ()
    if max_scan and int(max_scan) > 0:
        query += " LIMIT ?"
        params = (int(max_scan),)
    with closing(get_connection()) as conn:
        candidates = conn.execute(query, params).fetchall()

    activated: list[dict[str, Any]] = []
    skipped = 0
    started = time.monotonic()
    for row in candidates:
        if len(activated) >= safe_limit:
            break
        if time.monotonic() - started > max_translate_budget_sec and activated:
            break
        try:
            res = activate_word(
                int(row["id"]),
                generate_tts=generate_tts,
                sync_vocab=False,
            )
            if not res.get("already_active"):
                activated.append(
                    {
                        "word_id": int(row["id"]),
                        "lemma": row["lemma"],
                        "display_headword": row["display_headword"],
                        "card_id": res.get("card_id"),
                        "sentence_ids": res.get("sentence_ids") or [],
                    }
                )
        except (ActivationNeedsDraft, ValueError):
            skipped += 1
            continue
        except LookupError:
            skipped += 1
            continue

    if activated:
        sync_master_vocabulary()
    return {
        "ok": True,
        "activated": activated,
        "activated_count": len(activated),
        "skipped_without_uk": skipped,
        "requested": safe_limit,
    }
