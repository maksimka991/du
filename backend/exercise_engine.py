"""
Динамічний генератор контекстних вправ (Фаза 1) із поточної бази речень
та об'єднаний сервіс видачі даних для всіх вкладок «Комбайна».
"""

import re
from typing import Any, Optional

from backend.database import get_all_cards, get_dictionary_words
from backend.grammar_catalog import (
    COLLOCATION_ITEMS,
    CONTEXT_REMIX_ITEMS,
    GRAMMAR_LABS,
    MINI_DIALOGUES,
    MINIMAL_PAIRS_ITEMS,
    STORY_PACKS,
)

ARTICLE_AND_PRONOUN_FORMS = {
    "der", "die", "das", "den", "dem", "des",
    "ein", "eine", "einen", "einem", "einer", "eines",
    "kein", "keine", "keinen", "keinem", "keiner",
    "mein", "meine", "meinen", "meinem", "meiner",
    "dein", "deine", "deinen", "deinem", "deiner",
    "sein", "seine", "seinen", "seinem", "unser", "unseren", "unserem",
    "mir", "mich", "dir", "dich", "ihm", "ihr", "uns", "euch",
}

PREPOSITIONS_SET = {
    "in", "im", "ins", "auf", "an", "am", "ans", "vor", "hinter", "über",
    "unter", "neben", "zwischen", "mit", "bei", "beim", "von", "vom", "zu",
    "zum", "zur", "nach", "für", "ohne", "um", "gegen", "wegen", "aus",
}

SUBORDINATE_MARKERS = (
    ", damit ", ", dass ", ", weil ", ", obwohl ", ", bevor ",
    ", wenn ", ", als ", ", wie ", ", sodass ", ", deshalb ", ", denn ",
)


def _order_cards(cards: list[dict[str, Any]], ladder: bool) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """
    Повертає пари (card, sentence).
    Якщо ladder=True («🪜 Драбинкою») — тримає всі 3 рівні одного слова строго підряд: просте -> середнє -> складніше.
    Якщо ladder=False («🎲 Врозкид») — чергує слова між собою (спочатку прості різних слів, потім середні, потім складніші).
    """
    pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    if ladder:
        for card in cards:
            for sent in card.get("sentences", []):
                pairs.append((card, sent))
    else:
        max_len = max((len(c.get("sentences", [])) for c in cards), default=0)
        for s_idx in range(max_len):
            for card in cards:
                sents = card.get("sentences", [])
                if s_idx < len(sents):
                    pairs.append((card, sents[s_idx]))
    return pairs


def _build_smart_chunks(de_text: str) -> list[str]:
    """
    Розбиває німецьке речення на осмислені синтаксичні блоки (4–7 блоків),
    склеюючи прийменник + артикль + прикметник + іменник в один блок,
    щоб уникати штучних фальшивих помилок порядку слів.
    """
    words = de_text.strip().split()
    if len(words) <= 4:
        return words

    chunks: list[str] = []
    i = 0
    while i < len(words):
        w = words[i]
        low = w.lower().strip(",.?!;")
        # Якщо прийменник — склеюємо його з артиклем та іменником до кінця іменної групи
        if low in PREPOSITIONS_SET and i + 1 < len(words):
            group = [w]
            i += 1
            while i < len(words):
                nxt = words[i]
                group.append(nxt)
                i += 1
                # Іменник з великої літери або займенник або кома завершують прийменникову групу
                stripped = nxt.strip(",.?!;")
                if (stripped and stripped[0].isupper()) or nxt.endswith((",", ".", "?", "!")) or len(group) >= 3:
                    break
            chunks.append(" ".join(group))
            continue

        # Якщо артикль / присвійний займенник перед іменником
        if low in ARTICLE_AND_PRONOUN_FORMS and low not in {"mir", "mich", "dir", "dich", "uns", "euch", "ihm"} and i + 1 < len(words):
            group = [w]
            i += 1
            while i < len(words):
                nxt = words[i]
                group.append(nxt)
                i += 1
                stripped = nxt.strip(",.?!;")
                if (stripped and stripped[0].isupper()) or nxt.endswith((",", ".", "?", "!")) or len(group) >= 3:
                    break
            chunks.append(" ".join(group))
            continue

        chunks.append(w)
        i += 1

    return chunks


def build_context_exercises(
    category: Optional[str] = None,
    ladder: bool = False,
) -> dict[str, Any]:
    cards = get_all_cards(category=category if category and category != "all" else None)
    pairs = _order_cards(cards, ladder=ladder)

    cloze_grammar: list[dict[str, Any]] = []
    cloze_audio: list[dict[str, Any]] = []
    order_full: list[dict[str, Any]] = []
    order_clause: list[dict[str, Any]] = []
    vanishing: list[dict[str, Any]] = []
    skeleton: list[dict[str, Any]] = []
    audio_zoom: list[dict[str, Any]] = []

    for card, sent in pairs:
        de = sent["de"]
        uk = sent["uk"]
        tokens = sent.get("tokens") or []
        words_raw = de.split()
        tag = (sent.get("grammar_tags") or [card["category"]])[0]

        # 1. Smart Cloze: Граматика і форми (шукаємо змінений артикль/займенник або дієслово)
        target_word = ""
        hint = ""
        for raw_w in words_raw:
            clean_w = raw_w.strip(",.?!;")
            if clean_w.lower() in {"meinen", "deinen", "keinen", "einen", "dem", "den", "mir", "dich", "darauf", "unseren", "seinem"}:
                target_word = clean_w
                hint = "Артикль / займенник у потрібному відмінку"
                break
        if not target_word:
            verb_tok = next((t for t in tokens if t.get("pos") == "verb"), None)
            if verb_tok:
                target_word = verb_tok["word"]
                inf = (verb_tok.get("popup") or {}).get("infinitive") or verb_tok["word"]
                hint = f"Дієслово: {inf}"
            elif tokens:
                target_word = tokens[0]["word"]
                hint = f"Форма слова ({card['headword']})"

        if target_word and target_word in de:
            masked_de = re.sub(rf"\b{re.escape(target_word)}\b", "___", de, count=1)
            if masked_de != de:
                cloze_grammar.append({
                    "id": f"cg_{sent['id']}",
                    "sentence_id": sent["id"],
                    "headword": card["headword"],
                    "level": sent["level"],
                    "de_template": masked_de,
                    "full_de": de,
                    "answer": target_word,
                    "hint": hint,
                    "uk": uk,
                    "audio_de_normal": sent.get("audio_de_normal", ""),
                    "audio_de_slow": sent.get("audio_de_slow", ""),
                    "grammar_tag": tag,
                    "notes": sent.get("complexity_notes", []),
                })

        # 2. Smart Cloze: Аудіо-Cloze (ховає ключовий токен картки для сприйняття на слух)
        focus_tok = next(
            (t for t in tokens if t.get("pos", "").startswith("noun") or t.get("pos") == "verb"),
            tokens[0] if tokens else None,
        )
        audio_target = focus_tok["word"] if focus_tok else (words_raw[-1].strip(",.?!") if words_raw else "")
        if audio_target and audio_target in de:
            masked_audio = re.sub(rf"\b{re.escape(audio_target)}\b", "___", de, count=1)
            if masked_audio != de:
                cloze_audio.append({
                    "id": f"ca_{sent['id']}",
                    "sentence_id": sent["id"],
                    "headword": card["headword"],
                    "level": sent["level"],
                    "de_template": masked_audio,
                    "full_de": de,
                    "answer": audio_target,
                    "uk": uk,
                    "audio_de_normal": sent.get("audio_de_normal", ""),
                    "audio_de_slow": sent.get("audio_de_slow", ""),
                    "grammar_tag": tag,
                })

        # 3. Конструктор порядку слів (Satzklammer)
        chunks = _build_smart_chunks(de)
        if len(chunks) >= 3:
            order_full.append({
                "id": f"ord_{sent['id']}",
                "sentence_id": sent["id"],
                "headword": card["headword"],
                "level": sent["level"],
                "chunks": chunks,
                "full_de": de,
                "uk": uk,
                "audio_de_normal": sent.get("audio_de_normal", ""),
                "grammar_tag": tag,
                "notes": sent.get("complexity_notes", []),
            })

        # 4. Конструктор: Хвіст після сполучника (для складних речень із комою)
        if "," in de:
            left, right = de.split(",", 1)
            right_clean = right.strip()
            right_chunks = _build_smart_chunks(right_clean)
            if len(right_chunks) >= 3 and (
                any(m in de for m in SUBORDINATE_MARKERS)
                or de.lower().startswith(("obwohl ", "weil ", "wenn ", "bevor ", "da ", "als "))
            ):
                # Якщо сполучник іде одразу після коми, приєднуємо його до лівої зафіксованої частини як тригер!
                first_rw = right_chunks[0]
                if first_rw.lower() in {"damit", "dass", "weil", "obwohl", "bevor", "wenn", "als", "wie", "sodass", "deshalb", "denn"} and len(right_chunks) >= 4:
                    prefix_text = f"{left.strip()}, {first_rw}"
                    tail_chunks = right_chunks[1:]
                else:
                    prefix_text = f"{left.strip()},"
                    tail_chunks = right_chunks

                order_clause.append({
                    "id": f"cl_{sent['id']}",
                    "sentence_id": sent["id"],
                    "headword": card["headword"],
                    "level": sent["level"],
                    "fixed_prefix": prefix_text,
                    "tail_chunks": tail_chunks,
                    "full_de": de,
                    "uk": uk,
                    "audio_de_normal": sent.get("audio_de_normal", ""),
                    "grammar_tag": tag,
                    "notes": sent.get("complexity_notes", []),
                })

        # 5. Розчинення речення (Vanishing Context — 4 кроки)
        verb_words = {t["word"] for t in tokens if t.get("pos") == "verb" or t.get("frame_id")}
        all_token_words = {t["word"] for t in tokens}
        step2_words = []
        step3_words = []
        for idx_w, rw in enumerate(words_raw):
            cw = rw.strip(",.?!;")
            punct = rw[len(cw):]
            if cw in verb_words:
                step2_words.append("____" + punct)
            else:
                step2_words.append(rw)
            if idx_w == 0 or (cw not in all_token_words and len(cw) <= 3):
                step3_words.append(rw)
            else:
                step3_words.append("____" + punct)

        vanishing.append({
            "id": f"van_{sent['id']}",
            "sentence_id": sent["id"],
            "headword": card["headword"],
            "level": sent["level"],
            "step1_full": de,
            "step2_no_frame": " ".join(step2_words),
            "step3_anchors": " ".join(step3_words),
            "uk": uk,
            "audio_de_normal": sent.get("audio_de_normal", ""),
            "grammar_tag": tag,
        })

        # 6. Кістяк речення (Skeleton Translation)
        skel_parts: list[str] = []
        for t in tokens:
            p = t.get("popup") or {}
            if p.get("type") == "noun":
                skel_parts.append(f"[{p.get('singular_nom') or t['word']}]")
            elif p.get("type") == "verb":
                skel_parts.append(f"[{p.get('infinitive') or t['word']}]")
            else:
                skel_parts.append(f"[{t['word']}]")
        skeleton.append({
            "id": f"sk_{sent['id']}",
            "sentence_id": sent["id"],
            "headword": card["headword"],
            "level": sent["level"],
            "uk": uk,
            "skeleton_hint": " · ".join(skel_parts) if skel_parts else card["headword"],
            "full_de": de,
            "tokens": tokens,
            "audio_de_normal": sent.get("audio_de_normal", ""),
            "audio_de_slow": sent.get("audio_de_slow", ""),
            "grammar_tag": tag,
            "notes": sent.get("complexity_notes", []),
        })

        # 7. Аудіо-зум
        audio_zoom.append({
            "id": f"az_{sent['id']}",
            "sentence_id": sent["id"],
            "headword": card["headword"],
            "level": sent["level"],
            "full_de": de,
            "uk": uk,
            "tokens": tokens,
            "audio_de_normal": sent.get("audio_de_normal", ""),
            "audio_de_slow": sent.get("audio_de_slow", ""),
            "grammar_tag": tag,
            "notes": sent.get("complexity_notes", []),
        })

    # 8. Вгадай слово за 3 контекстами (Triple-Context Cloze)
    triple_context: list[dict[str, Any]] = []
    for card in cards:
        sents = card.get("sentences") or []
        if len(sents) < 2:
            continue
        bare_head = re.sub(r"^(der|die|das|sich)\s+", "", card["spoken_lemma"], flags=re.IGNORECASE).strip()
        stem = bare_head[: max(4, len(bare_head) - 2)] if len(bare_head) >= 5 else bare_head

        masked_list = []
        forms_found = []
        for s in sents:
            de_s = s["de"]
            m = re.search(rf"\b([A-Za-zÄÖÜäöüß]*{re.escape(stem)}[A-Za-zÄÖÜäöüß]*)\b", de_s, flags=re.IGNORECASE)
            if not m and bare_head.endswith("en"):
                # Для сильних дієслів із чергуванням кореня (geben -> gibst/gibt/gegeben, helfen -> hilfst/half/geholfen)
                card_verb_tok = next(
                    (
                        t for t in (s.get("tokens") or [])
                        if ((t.get("popup") or {}).get("infinitive") or "").lower() == bare_head.lower()
                    ),
                    None,
                )
                if card_verb_tok:
                    found_w = card_verb_tok["word"]
                    masked_s = re.sub(rf"\b{re.escape(found_w)}\b", "[ ___ ]", de_s, count=1)
                    masked_list.append({"level": s["level"], "masked_de": masked_s, "full_de": de_s, "uk": s["uk"], "form": found_w})
                    forms_found.append(found_w)
                    continue
            if m:
                found_w = m.group(1)
                masked_s = de_s[: m.start(1)] + "[ ___ ]" + de_s[m.end(1) :]
                masked_list.append({"level": s["level"], "masked_de": masked_s, "full_de": de_s, "uk": s["uk"], "form": found_w})
                forms_found.append(found_w)

        if len(masked_list) >= 2:
            triple_context.append({
                "id": f"tc_{card['id']}",
                "card_id": card["id"],
                "answer_headword": card["spoken_lemma"],
                "bare_answer": bare_head,
                "translation": card["translation"],
                "pos_hint": card["category"],
                "sentences": masked_list,
                "forms_found": forms_found,
            })

    return {
        "ladder": ladder,
        "exercises": {
            "cloze_grammar": cloze_grammar,
            "cloze_audio": cloze_audio,
            "cloze_collocation": COLLOCATION_ITEMS,
            "triple_context": triple_context,
            "order_full": order_full,
            "order_clause": order_clause,
            "vanishing": vanishing,
            "skeleton": skeleton,
            "audio_zoom": audio_zoom,
            "mini_dialogue": MINI_DIALOGUES,
            "context_remix": CONTEXT_REMIX_ITEMS,
            "minimal_pairs": MINIMAL_PAIRS_ITEMS,
            "story_pack": STORY_PACKS,
        },
    }


def get_grammar_labs_overview() -> list[dict[str, Any]]:
    result = []
    for slug, mod in GRAMMAR_LABS.items():
        vocab_matches = get_dictionary_words(module_slug=slug, limit=250)
        result.append({
            "slug": slug,
            "title": mod["title"],
            "icon": mod["icon"],
            "rule_summary": mod["rule_summary"],
            "sub_exercises_count": len(mod["sub_exercises"]),
            "total_items": sum(len(sub["items"]) for sub in mod["sub_exercises"]),
            "matching_user_words_count": len(vocab_matches["words"]),
        })
    return result


def get_grammar_lab_detail(slug: str) -> Optional[dict[str, Any]]:
    mod = GRAMMAR_LABS.get(slug)
    if not mod:
        return None
    vocab_matches = get_dictionary_words(module_slug=slug, limit=250)
    return {
        **mod,
        "user_words": vocab_matches["words"],
    }
