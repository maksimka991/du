"""
Динамічний генератор контекстних вправ (Фаза 1) із поточної бази речень
та об'єднаний сервіс видачі даних для всіх вкладок «Комбайна».
"""

import hashlib
import re
from datetime import datetime, timezone
from typing import Any, Optional

from backend.database import (
    REMOVED_EXERCISE_TYPES,
    get_all_cards,
    get_connection,
    get_dictionary_words,
    get_item_progress_map,
    get_module_word_counts,
    get_weak_items_count,
    get_weak_items_list,
    sync_auto_word_status,
    sync_auto_word_status_if_mastered,
)
from contextlib import closing
from backend.grammar_catalog import (
    COLLOCATION_ITEMS,
    CONTEXT_REMIX_ITEMS,
    GRAMMAR_LABS,
    MINIMAL_PAIRS_ITEMS,
)
from backend.review import get_review_due_count
from backend.vocab_parser import normalize_lemma

# Усі 11 активних контекстних вправ (10 карточних у WORD_MASTERY_EXERCISES + 11 · Синоніми)
WORD_MASTERY_EXERCISES = (
    "cloze_grammar",
    "cloze_audio",
    "order_full",
    "order_clause",
    "cloze_collocation",
    "vanishing",
    "skeleton",
    "audio_zoom",
    "context_remix",
    "minimal_pairs",
)

EXERCISE_SHORT_LABELS = {
    "cloze_grammar": "1 · Cloze: Граматика",
    "cloze_audio": "2 · Аудіо-Cloze",
    "cloze_collocation": "3 · Колокації",
    "order_full": "4 · Конструктор",
    "order_clause": "5 · Хвіст після сполучника",
    "vanishing": "6 · Розчинення",
    "skeleton": "7 · Кістяк",
    "audio_zoom": "8 · Аудіо-зум",
    "context_remix": "9 · Перебудова",
    "minimal_pairs": "10 · Речення-близнюки",
    "synonyms_nuance": "11 · Синоніми",
}

_STATUS_SORT_PRIORITY = {"failed": 0, "hinted": 1, "due": 2, "new": 3, "passed": 4}


def _grammar_item_key(slug: str, sub_slug: str, item: dict[str, Any]) -> str:
    """Стабільний ключ завдання граматики (за explicit id або sha1 від prompt), незалежний від індексу."""
    if item.get("id"):
        return f"grammar:{slug}:{sub_slug}:{item['id']}"
    digest = hashlib.sha1(str(item.get("prompt") or "").strip().encode("utf-8")).hexdigest()[:10]
    return f"grammar:{slug}:{sub_slug}:{digest}"


def migrate_legacy_grammar_keys() -> dict[str, int]:
    """
    Одноразово мігрує старі індексні ключі (grammar:{slug}:{sub}:{0..999})
    та старі sha1(prompt)[:10] hash-ключі у нові явні стабільні id-ключі без втрати прогресу.
    """
    migrated = 0
    removed = 0
    hash_to_new: dict[str, str] = {}
    for slug, mod in GRAMMAR_LABS.items():
        for sub in mod.get("sub_exercises", []):
            for it in sub.get("items", []):
                if not it.get("id"):
                    continue
                old_hash = hashlib.sha1(str(it.get("prompt") or "").strip().encode("utf-8")).hexdigest()[:10]
                hash_to_new[f"grammar:{slug}:{sub['slug']}:{old_hash}"] = _grammar_item_key(slug, sub["slug"], it)

    with closing(get_connection()) as conn, conn:
        rows = conn.execute(
            "SELECT item_key FROM item_progress WHERE item_key LIKE 'grammar:%'"
        ).fetchall()
        for r in rows:
            old_key = str(r["item_key"])
            new_key = None

            if old_key in hash_to_new and hash_to_new[old_key] != old_key:
                new_key = hash_to_new[old_key]
            else:
                parts = old_key.split(":")
                # Захист від плутання 10-символьного all-digit хешу з числовим індексом
                if len(parts) == 4 and parts[3].isdigit() and len(parts[3]) <= 3:
                    slug, sub_slug, idx = parts[1], parts[2], int(parts[3])
                    mod = GRAMMAR_LABS.get(slug)
                    if mod:
                        for sub in mod.get("sub_exercises", []):
                            if sub["slug"] == sub_slug and 0 <= idx < len(sub.get("items", [])):
                                new_key = _grammar_item_key(slug, sub_slug, sub["items"][idx])
                                break
                    if not new_key:
                        conn.execute("DELETE FROM item_progress WHERE item_key = ?", (old_key,))
                        removed += 1
                        continue

            if new_key and new_key != old_key:
                exists_new = conn.execute(
                    "SELECT 1 FROM item_progress WHERE item_key = ?", (new_key,)
                ).fetchone()
                if not exists_new:
                    conn.execute(
                        "UPDATE item_progress SET item_key = ? WHERE item_key = ?",
                        (new_key, old_key),
                    )
                    migrated += 1
                else:
                    conn.execute("DELETE FROM item_progress WHERE item_key = ?", (old_key,))
                    removed += 1
    return {"migrated": migrated, "removed": removed}


def format_exercise_label(exercise_type: str) -> str:
    """Повертає читабельну українську назву для будь-якої вправи або граматичної підвправи."""
    if exercise_type in EXERCISE_SHORT_LABELS:
        return EXERCISE_SHORT_LABELS[exercise_type]
    if exercise_type in REMOVED_EXERCISE_TYPES:
        return "🗑 Видалена вправа"
    if str(exercise_type).startswith("grammar:"):
        parts = str(exercise_type).split(":")
        if len(parts) >= 3:
            mod = GRAMMAR_LABS.get(parts[1]) or {}
            mod_title = mod.get("title") or parts[1]
            sub_title = parts[2]
            for s in mod.get("sub_exercises", []):
                if s["slug"] == parts[2]:
                    sub_title = s["title"]
                    break
            return f"{mod.get('icon', '📚')} {mod_title} · {sub_title}"
    return exercise_type


def _build_item_progress_info(
    item_key: str,
    progress_map: dict[str, dict[str, Any]],
    now_iso: str,
) -> dict[str, Any]:
    row = progress_map.get(item_key)
    if not row or (row.get("attempts") or 0) == 0:
        return {
            "item_key": item_key,
            "status": "new",
            "needs_review": False,
            "resolution_state": "none",
            "attempts": 0,
            "streak": 0,
            "fail_count": 0,
            "next_due_at": "",
        }
    resolution = str(row.get("resolution_state") or "none")
    next_due = str(row.get("next_due_at") or "")
    is_due = bool(next_due and next_due <= now_iso)
    if row.get("needs_review"):
        status = "failed"
    elif resolution == "hint_pending" and not is_due:
        status = "hinted"
    elif is_due:
        status = "due"
    else:
        status = "passed"
    return {
        "item_key": item_key,
        "status": status,
        "needs_review": bool(row.get("needs_review")),
        "resolution_state": resolution,
        "attempts": int(row.get("attempts") or 0),
        "streak": int(row.get("streak") or 0),
        "fail_count": int(row.get("fail_count") or 0),
        "next_due_at": next_due,
    }

# 14. Синоніми та відтінки значення (≤ B1, лексика зі словника + типові кластери)
SYNONYM_NUANCE_ITEMS: list[dict[str, Any]] = [
    {
        "id": "syn_1",
        "cluster_title": "Річ / Предмет / Об'єкт",
        "level": "B1",
        "prompt_de": "Bitte lassen Sie keinen [ ___ ] im Zug liegen!",
        "full_de": "Bitte lassen Sie keinen Gegenstand im Zug liegen!",
        "uk": "Будь ласка, не залишайте жодного предмета в потязі!",
        "context_hint": "Офіційне оголошення у транспорті: мається на увазі конкретна фізична річ.",
        "options": ["Gegenstand", "Objekt", "Ding", "Sache"],
        "answer": "Gegenstand",
        "explanation": "У нейтральних/офіційних оголошеннях про загублені фізичні речі завжди вживають «der Gegenstand».",
        "nuances": [
            {"word": "der Gegenstand", "note": "конкретний фізичний предмет (нейтрально / офіційно, напр. загублена річ)"},
            {"word": "das Ding", "note": "штука, річ (розмовне, коли не знаєш або не хочеш називати точно)"},
            {"word": "die Sache", "note": "річ або справа; у множині «meine Sachen» = мої особисті речі"},
            {"word": "das Objekt", "note": "об'єкт (нерухомість, музейний експонат, об'єкт дослідження)"},
        ],
    },
    {
        "id": "syn_2",
        "cluster_title": "Річ / Предмет / Об'єкт",
        "level": "A2",
        "prompt_de": "Ich muss heute noch meine [ ___ ] für den Urlaub packen.",
        "full_de": "Ich muss heute noch meine Sachen für den Urlaub packen.",
        "uk": "Мені сьогодні ще треба спакувати свої речі у відпустку.",
        "context_hint": "Повсякденна мова: особисті речі, одяг у валізу.",
        "options": ["Sachen", "Objekte", "Gegenstände", "Dinge"],
        "answer": "Sachen",
        "explanation": "«meine Sachen» — найприродніше німецьке слово для особистих речей/пожитків.",
        "nuances": [
            {"word": "die Sachen (Pl.)", "note": "особисті речі, одяг, пожитки (Sachen packen / aufräumen)"},
            {"word": "die Dinge (Pl.)", "note": "абстрактніші «речі / обставини» (viele Dinge erledigen)"},
            {"word": "die Gegenstände", "note": "конкретні предмети (звучить занадто офіційно для валізи)"},
            {"word": "die Objekte", "note": "об'єкти нерухомості / науки / мистецтва"},
        ],
    },
    {
        "id": "syn_3",
        "cluster_title": "Річ / Предмет / Об'єкт",
        "level": "B1",
        "prompt_de": "Die Maklerin zeigt uns heute ein interessantes [ ___ ] im Zentrum.",
        "full_de": "Die Maklerin zeigt uns heute ein interessantes Objekt im Zentrum.",
        "uk": "Рієлторка покаже нам сьогодні цікавий об'єкт (нерухомості) в центрі.",
        "context_hint": "Нерухомість, бізнес або огляд конкретного об'єкта.",
        "options": ["Objekt", "Ding", "Sache", "Gegenstand"],
        "answer": "Objekt",
        "explanation": "У сфері нерухомості, науки та мистецтва вживають саме «das Objekt».",
        "nuances": [
            {"word": "das Objekt", "note": "об'єкт нерухомості, дослідження, спостереження"},
            {"word": "der Gegenstand", "note": "фізичний предмет, який можна взяти в руки"},
            {"word": "das Ding", "note": "розмовна «штуковина»"},
            {"word": "die Sache", "note": "справа або повсякденна річ"},
        ],
    },
    {
        "id": "syn_4",
        "cluster_title": "Дешевий vs Вигідний",
        "level": "A2",
        "prompt_de": "Das Hotel hat einen tollen Service und ist trotzdem wirklich [ ___ ].",
        "full_de": "Das Hotel hat einen tollen Service und ist trotzdem wirklich günstig.",
        "uk": "Готель має чудовий сервіс і водночас справді вигідний за ціною.",
        "context_hint": "Позитивна оцінка: висока якість за розумні гроші (співвідношення ціна/якість).",
        "options": ["günstig", "billig", "teuer"],
        "answer": "günstig",
        "explanation": "Коли хвалимо хороше співвідношення ціни та якості, зазвичай кажуть «günstig» (вигідно), тоді як «billig» часто має відтінок дешевизни або нижчої якості.",
        "nuances": [
            {"word": "günstig", "note": "вигідний за ціною, доступний (зазвичай позитивна оцінка ціна/якість)"},
            {"word": "billig", "note": "просто дешевий; нерідко з відтінком «низької якості»"},
            {"word": "teuer", "note": "дорогий (антонім)"},
        ],
    },
    {
        "id": "syn_5",
        "cluster_title": "Важкий vs Складний",
        "level": "A2",
        "prompt_de": "Mein Koffer ist so [ ___ ]! Ich kann ihn kaum tragen.",
        "full_de": "Mein Koffer ist so schwer! Ich kann ihn kaum tragen.",
        "uk": "Моя валіза така важка! Я ледь можу її нести.",
        "context_hint": "Йдеться про фізичну вагу предмета.",
        "options": ["schwer", "schwierig", "stark"],
        "answer": "schwer",
        "explanation": "Для фізичної ваги підходить тільки «schwer»! А «schwierig» — це лише «складний для розуміння/виконання».",
        "nuances": [
            {"word": "schwer", "note": "важкий фізично (валіза) І також «тяжкий/складний» (іспит)"},
            {"word": "schwierig", "note": "тільки інтелектуально складний / непростий (завдання, ситуація, питання)"},
            {"word": "stark", "note": "сильний (вітер, людина, кава)"},
        ],
    },
    {
        "id": "syn_6",
        "cluster_title": "Дивитися / Розглядати / Оглядати",
        "level": "A2",
        "prompt_de": "Im Urlaub möchten wir die alte Kirche und das Museum mit einer Führung [ ___ ].",
        "full_de": "Im Urlaub möchten wir die alte Kirche und das Museum mit einer Führung besichtigen.",
        "uk": "У відпустці ми хочемо оглянути стару церкву та музей з екскурсією.",
        "context_hint": "Туризм: цілеспрямований огляд визначних пам'яток з екскурсією.",
        "options": ["besichtigen", "gucken", "fernsehen"],
        "answer": "besichtigen",
        "explanation": "Для пам'яток, музеїв, замків з екскурсією чи огляду квартири в німецькій вживають точне дієслово «besichtigen».",
        "nuances": [
            {"word": "besichtigen", "note": "оглядати пам'ятки, місто, музей або квартиру (часто з екскурсією)"},
            {"word": "anschauen", "note": "уважно дивитися / розглядати (фільм, фото, вітрину)"},
            {"word": "gucken", "note": "розмовне «глянути / подивитися» (Guck mal!)"},
            {"word": "fernsehen", "note": "дивитися телевізор"},
        ],
    },
    {
        "id": "syn_7",
        "cluster_title": "Відпустка vs Канікули",
        "level": "A2",
        "prompt_de": "Im August nehmen meine Eltern zwei Wochen [ ___ ] und fahren ans Meer.",
        "full_de": "Im August nehmen meine Eltern zwei Wochen Urlaub und fahren ans Meer.",
        "uk": "У серпні мої батьки беруть два тижні відпустки й їдуть на море.",
        "context_hint": "Дорослі беруть відпочинок на роботі.",
        "options": ["Urlaub", "Ferien", "Freizeit"],
        "answer": "Urlaub",
        "explanation": "Дорослі на роботі беруть «Urlaub» (однина), а «die Ferien» (множина) — це канікули у школі чи університеті.",
        "nuances": [
            {"word": "der Urlaub", "note": "відпустка дорослих на роботі (Urlaub nehmen / machen)"},
            {"word": "die Ferien (Pl.)", "note": "шкільні або студентські канікули (Sommerferien)"},
            {"word": "die Freizeit", "note": "вільний час після роботи / у вихідні"},
        ],
    },
    {
        "id": "syn_8",
        "cluster_title": "Сміття vs Відходи",
        "level": "A2",
        "prompt_de": "Kannst du bitte den [ ___ ] rausbringen? Der Eimer ist schon voll.",
        "full_de": "Kannst du bitte den Müll rausbringen? Der Eimer ist schon voll.",
        "uk": "Можеш, будь ласка, винести сміття? Відро вже повне.",
        "context_hint": "Домашня побутова ситуація (сміттєве відро на кухні).",
        "options": ["Müll", "Abfall", "Schmutz"],
        "answer": "Müll",
        "explanation": "У побуті вдома майже завжди кажуть «den Müll rausbringen» і «der Mülleimer».",
        "nuances": [
            {"word": "der Müll", "note": "побутове сміття вдома (Mülleimer, Müll trennen)"},
            {"word": "der Abfall", "note": "відходи — більш офіційне/технічне слово (Bioabfall, Sondermüll)"},
            {"word": "der Schmutz", "note": "бруд (на підлозі, одязі)"},
        ],
    },
    {
        "id": "syn_9",
        "cluster_title": "Тихий vs Спокійний",
        "level": "A2",
        "prompt_de": "Sprich bitte etwas [ ___ ]! Das Baby schläft gerade.",
        "full_de": "Sprich bitte etwas leiser! Das Baby schläft gerade.",
        "uk": "Говори, будь ласка, трохи тихіше! Дитина зараз спить.",
        "context_hint": "Йдеться саме про гучність голосу / звуку.",
        "options": ["leiser", "ruhiger", "langsamer"],
        "answer": "leiser",
        "explanation": "Для гучності звуку чи голосу використовується «leise / leiser» (антонім до «laut»). «ruhig» — це «спокійний, без шуму й метушні».",
        "nuances": [
            {"word": "leise (leiser)", "note": "тихий за гучністю (голос, музика, телевізор)"},
            {"word": "ruhig (ruhiger)", "note": "спокійний, без метушні (тиха вулиця, спокійна людина, Bleib ruhig!)"},
            {"word": "langsam", "note": "повільний (темп, швидкість)"},
        ],
    },
    {
        "id": "syn_10",
        "cluster_title": "Прокидатися vs Вставати",
        "level": "A2",
        "prompt_de": "Ich wache um 7 Uhr auf, aber ich [ ___ ] erst um 7:15 Uhr auf.",
        "full_de": "Ich wache um 7 Uhr auf, aber ich stehe erst um 7:15 Uhr auf.",
        "uk": "Я прокидаюся о 7-й, але встаю (з ліжка) лише о 7:15.",
        "context_hint": "Фізично піднятися з ліжка після пробудження.",
        "options": ["stehe", "wache", "bleibe"],
        "answer": "stehe",
        "explanation": "«aufwachen» = відкрити очі (прокинутися), а «aufstehen» = фізично встати з ліжка.",
        "nuances": [
            {"word": "aufwachen", "note": "прокинутися (перестати спати, відкрити очі)"},
            {"word": "aufstehen", "note": "встати з ліжка / зі стільця"},
            {"word": "liegen bleiben", "note": "залишитися лежати"},
        ],
    },
    {
        "id": "syn_11",
        "cluster_title": "Говорити / Розповідати / Телефонувати",
        "level": "A2",
        "prompt_de": "Komm, setz dich! Du musst mir unbedingt [ ___ ], was passiert ist.",
        "full_de": "Komm, setz dich! Du musst mir unbedingt erzählen, was passiert ist.",
        "uk": "Заходь, сідай! Ти обов'язково маєш мені розповісти, що трапилося.",
        "context_hint": "Переказати цілу історію або подію в деталях.",
        "options": ["erzählen", "sprechen", "telefonieren", "fragen"],
        "answer": "erzählen",
        "explanation": "Коли йдеться про історію, новини чи переказ подій — вживаємо «erzählen» (+ Dativ: mir erzählen).",
        "nuances": [
            {"word": "erzählen", "note": "розповідати історію, подію, новини (jemandem etwas erzählen)"},
            {"word": "sprechen", "note": "розмовляти (mit + Dat) або володіти мовою (Deutsch sprechen)"},
            {"word": "telefonieren", "note": "розмовляти саме телефоном"},
            {"word": "fragen", "note": "питати, ставити запитання (не розповідати)"},
        ],
    },
    {
        "id": "syn_12",
        "cluster_title": "Негайно / Скоро / Пізніше",
        "level": "A2",
        "prompt_de": "Ich habe gerade keine Zeit. Ich rufe dich [ ___ ] zurück.",
        "full_de": "Ich habe gerade keine Zeit. Ich rufe dich später zurück.",
        "uk": "Я зараз не маю часу. Передзвоню тобі пізніше.",
        "context_hint": "Не зараз, а через деякий час по тому.",
        "options": ["später", "sofort", "bald"],
        "answer": "später",
        "explanation": "«später» означає «пізніше» (після певного часу), «sofort» — «негайно», а «bald» — «незабаром / скоро».",
        "nuances": [
            {"word": "sofort", "note": "негайно, прямо зараз, без затримки"},
            {"word": "bald", "note": "незабаром, скоро (через кілька днів/тижнів або найближчим часом)"},
            {"word": "später", "note": "пізніше (через годину, ввечері, потім)"},
        ],
    },
]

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


def _build_word_tiles(de_text: str, tokens: list[dict[str, Any]]) -> list[str]:
    """
    Розбиває речення для вправи «5 · Конструктор» на окремі слова (без склеювання пар)
    і переводить перше слово речення в нижній регістр (якщо це не іменник),
    щоб велика літера на початку не була підказкою.
    """
    words = [w for w in de_text.strip().split() if w]
    if not words:
        return []
    noun_words = {
        str(t.get("word") or "").strip(",.;:!?")
        for t in (tokens or [])
        if str(t.get("pos") or "").startswith("noun")
    }
    first_clean = words[0].strip(",.;:!?")
    if first_clean and first_clean not in noun_words and words[0][0].isupper():
        words[0] = words[0][0].lower() + words[0][1:]
    return words


_VOCAB_ARTICLE_TOKENS = {"der", "die", "das"}
_VOCAB_IGNORED_PARTS = {"sich"}


def _load_user_vocab_forms() -> tuple[set[str], set[str]]:
    """
    Завантажує з таблиці words усі чисті леми/форми слів словника користувача
    (окремо повертає набір займенникових/артиклевих форм із словника pronouns/words
    та загальний набір усіх слів/форм словника).
    """
    import json

    vocab_forms: set[str] = set()
    pronoun_forms: set[str] = set()
    try:
        with closing(get_connection()) as conn:
            rows = conn.execute(
                "SELECT lemma, spoken_lemma, pos, plural, morphology_json FROM words"
            ).fetchall()
    except Exception:
        return vocab_forms, pronoun_forms

    skip_aux = {"hat", "ist", "sind", "war", "sich", "etwas", "jemanden", "jemandem", "akk", "dat", "gen"}
    for r in rows:
        pos = str(r["pos"] or "")
        for raw in (r["lemma"], r["spoken_lemma"], r["plural"]):
            if not raw:
                continue
            cleaned = re.sub(r"\(.*?\)", " ", str(raw))
            cleaned = re.sub(r"\+\s*(Akk|Dat|Gen)\.?.*", " ", cleaned, flags=re.IGNORECASE)
            for tok in re.findall(r"[A-Za-zÄÖÜäöüß]+", cleaned):
                low = tok.lower()
                if len(low) >= 2 and low not in skip_aux:
                    vocab_forms.add(low)
                    if pos == "pronoun":
                        pronoun_forms.add(low)
        try:
            morph = json.loads(r["morphology_json"] or "{}")
        except Exception:
            morph = {}
        for mkey in ("praesens_er", "praeteritum", "perfekt", "plural", "forms"):
            mval = str(morph.get(mkey) or "")
            if not mval:
                continue
            for tok in re.findall(r"[A-Za-zÄÖÜäöüß]+", mval):
                low = tok.lower()
                if len(low) >= 2 and low not in skip_aux:
                    vocab_forms.add(low)
                    if pos == "pronoun":
                        pronoun_forms.add(low)
    return vocab_forms, pronoun_forms


def _vocab_candidate_parts(raw: Any) -> list[str]:
    text = str(raw or "").strip()
    if not text:
        return []
    text = re.sub(r"\(.*?\)", " ", text)
    text = re.sub(r"\+\s*(?:Akk|Dat|Gen)\.?.*$", " ", text, flags=re.IGNORECASE)
    parts = [p.lower() for p in re.findall(r"[A-Za-zÄÖÜäöüß]+", text)]
    return [p for p in parts if p not in _VOCAB_ARTICLE_TOKENS and p not in _VOCAB_IGNORED_PARTS]


def _token_in_user_vocab(tok: dict[str, Any], vocab_forms: set[str]) -> bool:
    """Строго: токен належить до словника, лише якщо його повна форма/лема/інфінітив є у словнику користувача."""
    if not vocab_forms:
        return False
    popup = tok.get("popup") or {}
    for raw in (
        tok.get("word"),
        tok.get("lemma"),
        popup.get("infinitive"),
        popup.get("singular_nom"),
    ):
        parts = _vocab_candidate_parts(raw)
        if parts and all(p in vocab_forms for p in parts):
            return True
    return False


_AUX_INFINITIVES = {"sein", "haben", "werden"}


def _audio_focus_score(tok: dict[str, Any], card_headword: str) -> int:
    """Оцінка токена для Аудіо-Cloze: цільове слово картки та повнозначні слова важливіші за допоміжні дієслова."""
    target_parts = _vocab_candidate_parts(card_headword)
    popup = tok.get("popup") or {}
    candidates = (
        tok.get("word"),
        tok.get("lemma"),
        popup.get("infinitive"),
        popup.get("singular_nom"),
    )
    is_target = bool(target_parts) and any(
        _vocab_candidate_parts(raw) == target_parts for raw in candidates
    )
    pos = str(tok.get("pos") or "")
    inf = str(popup.get("infinitive") or "").strip().lower()
    score = 0
    if is_target:
        score += 10
    if pos.startswith("noun"):
        score += 4
    elif pos == "verb":
        score += 3
    if inf in _AUX_INFINITIVES:
        score -= 5
    return score


def _pick_audio_focus_token(tokens: list[dict[str, Any]], card_headword: str) -> Optional[dict[str, Any]]:
    if not tokens:
        return None
    best_tok = tokens[0]
    best_score = _audio_focus_score(best_tok, card_headword)
    for tok in tokens[1:]:
        score = _audio_focus_score(tok, card_headword)
        if score > best_score:
            best_tok, best_score = tok, score
    return best_tok


def find_grammar_target_by_tag(grammar_tag: str) -> Optional[dict[str, Any]]:
    """Знаходить граматичну підвправу за її людською назвою (для клікабельних weak tags у радарі)."""
    tag = str(grammar_tag or "").strip()
    if not tag:
        return None
    for slug, mod in GRAMMAR_LABS.items():
        for sub in mod.get("sub_exercises", []):
            if str(sub.get("title") or "").strip() != tag:
                continue
            items = sub.get("items") or []
            if not items:
                continue
            item = items[0]
            ikey = _grammar_item_key(slug, sub["slug"], item)
            return {
                "kind": "grammar",
                "module_slug": slug,
                "sub_slug": sub["slug"],
                "item_key": ikey,
                "label": f"{mod.get('icon', '📚')} {mod['title']} · {sub['title']}",
            }
    return None


def _filter_static_items_by_cards(
    items: list[dict[str, Any]],
    cards: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Звужує статичний список вправ до елементів, що стосуються карток обраної категорії."""
    card_lemmas: set[str] = set()
    card_bare_words: set[str] = set()
    for c in cards:
        hw = str(c.get("headword") or "")
        nl = normalize_lemma(hw).lower()
        if nl:
            card_lemmas.add(nl)
        bare = re.sub(r"^(der|die|das|sich)\s+", "", str(c.get("spoken_lemma") or hw), flags=re.IGNORECASE).strip().lower()
        if len(bare) >= 3:
            card_bare_words.add(bare)
    if not card_lemmas and not card_bare_words:
        return []

    filtered: list[dict[str, Any]] = []
    for it in items:
        item_lemma = normalize_lemma(str(it.get("word_lemma") or "")).lower()
        if item_lemma and item_lemma in card_lemmas:
            filtered.append(it)
            continue
        blob_parts = [
            str(it.get("word_lemma") or ""),
            str(it.get("answer") or ""),
            str(it.get("full_de") or ""),
            str(it.get("de_template") or ""),
            str(it.get("base_de") or ""),
            str(it.get("target_de") or ""),
            str((it.get("sent_a") or {}).get("full_de") or ""),
            str((it.get("sent_b") or {}).get("full_de") or ""),
            " ".join(str(o) for o in (it.get("options") or [])),
        ]
        blob_tokens = {t.lower() for t in re.findall(r"[A-Za-zÄÖÜäöüß]+", " ".join(blob_parts))}
        if blob_tokens & card_bare_words:
            filtered.append(it)
    return filtered


def build_context_exercises(
    category: Optional[str] = None,
    ladder: bool = False,
    smart_sort: bool = True,
) -> dict[str, Any]:
    is_filtered_category = bool(category and category != "all")
    cards = get_all_cards(category=category if is_filtered_category else None)
    pairs = _order_cards(cards, ladder=ladder)
    vocab_forms, pronoun_forms = _load_user_vocab_forms()
    # Базові відмінкові форми артиклів/займенників — дозволяємо в Cloze ТІЛЬКИ якщо вони є у словнику користувача
    allowed_case_forms = (
        {"meinen", "deinen", "keinen", "einen", "dem", "den", "mir", "dich", "unseren", "seinem", "uns", "dir", "ihm"}
        & (pronoun_forms | vocab_forms)
    )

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

        # 1. Smart Cloze: Граматика і форми — маскуємо ВИКЛЮЧНО слова зі словника користувача або цільової картки
        target_word = ""
        hint = ""
        for raw_w in words_raw:
            clean_w = raw_w.strip(",.?!;")
            if clean_w.lower() in allowed_case_forms:
                target_word = clean_w
                hint = "Артикль / займенник у потрібному відмінку"
                break
        if not target_word:
            vocab_tokens = [t for t in tokens if _token_in_user_vocab(t, vocab_forms)]
            verb_tok = next((t for t in vocab_tokens if t.get("pos") == "verb"), None)
            if verb_tok:
                target_word = verb_tok["word"]
                inf = (verb_tok.get("popup") or {}).get("infinitive") or verb_tok["word"]
                hint = f"Дієслово: {inf}"
            elif vocab_tokens:
                target_word = vocab_tokens[0]["word"]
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

        # 2. Smart Cloze: Аудіо-Cloze (ховає ключовий токен картки зі словника для сприйняття на слух)
        vocab_audio_tokens = [t for t in tokens if _token_in_user_vocab(t, vocab_forms)]
        focus_tok = _pick_audio_focus_token(vocab_audio_tokens, card["headword"])
        audio_target = focus_tok["word"] if focus_tok else ""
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

        # 3. Конструктор порядку слів (Satzklammer) — по одному слову, без склеювання і з малою першою літерою
        end_punct_match = re.search(r"([.?!]+)$", de.strip())
        end_punct = end_punct_match.group(1) if end_punct_match else ""
        de_no_end_punct = de.strip()[: -len(end_punct)].rstrip() if end_punct else de.strip()

        chunks = _build_word_tiles(de_no_end_punct, tokens)
        if len(chunks) >= 3:
            order_full.append({
                "id": f"ord_{sent['id']}",
                "sentence_id": sent["id"],
                "headword": card["headword"],
                "level": sent["level"],
                "chunks": chunks,
                "end_punct": end_punct,
                "full_de": de,
                "uk": uk,
                "audio_de_normal": sent.get("audio_de_normal", ""),
                "grammar_tag": tag,
                "notes": sent.get("complexity_notes", []),
            })

        # 4. Конструктор: Хвіст після сполучника (для складних речень із комою)
        if "," in de_no_end_punct:
            left, right = de_no_end_punct.split(",", 1)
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
                    "end_punct": end_punct,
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

    collocations = _filter_static_items_by_cards(COLLOCATION_ITEMS, cards) if is_filtered_category else COLLOCATION_ITEMS
    remixes = _filter_static_items_by_cards(CONTEXT_REMIX_ITEMS, cards) if is_filtered_category else CONTEXT_REMIX_ITEMS
    minimal_pairs = _filter_static_items_by_cards(MINIMAL_PAIRS_ITEMS, cards) if is_filtered_category else MINIMAL_PAIRS_ITEMS
    synonyms = _filter_static_items_by_cards(SYNONYM_NUANCE_ITEMS, cards) if is_filtered_category else SYNONYM_NUANCE_ITEMS

    raw_exercises = {
        "cloze_grammar": cloze_grammar,
        "cloze_audio": cloze_audio,
        "cloze_collocation": collocations,
        "order_full": order_full,
        "order_clause": order_clause,
        "vanishing": vanishing,
        "skeleton": skeleton,
        "audio_zoom": audio_zoom,
        "context_remix": remixes,
        "minimal_pairs": minimal_pairs,
        "synonyms_nuance": synonyms,
    }

    progress_map = get_item_progress_map()
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    enriched_exercises: dict[str, list[dict[str, Any]]] = {}
    exercise_progress: dict[str, dict[str, int]] = {}

    for ex_key, items in raw_exercises.items():
        enriched_list = []
        passed = 0
        failed = 0
        new_cnt = 0
        for idx, it in enumerate(items):
            item_id = it.get("id") or f"idx_{idx}"
            item_key = f"wb:{ex_key}:{item_id}"
            prog = _build_item_progress_info(item_key, progress_map, now_iso)
            if prog["status"] == "failed":
                failed += 1
            elif prog["status"] == "passed":
                passed += 1
            else:
                new_cnt += 1
            enriched_list.append({**it, "item_key": item_key, "progress": prog})

        if smart_sort and not ladder:
            enriched_list.sort(key=lambda x: _STATUS_SORT_PRIORITY.get(x["progress"]["status"], 1))

        enriched_exercises[ex_key] = enriched_list
        exercise_progress[ex_key] = {
            "total": len(enriched_list),
            "passed": passed,
            "failed": failed,
            "new": new_cnt,
        }

    return {
        "ladder": ladder,
        "smart_sort": smart_sort,
        "exercise_progress": exercise_progress,
        "exercises": enriched_exercises,
    }


def get_grammar_labs_overview() -> list[dict[str, Any]]:
    progress_map = get_item_progress_map()
    word_counts = get_module_word_counts()
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    result = []
    for slug, mod in GRAMMAR_LABS.items():
        total_items = 0
        passed_items = 0
        failed_items = 0
        for sub in mod["sub_exercises"]:
            for it in sub["items"]:
                total_items += 1
                ikey = _grammar_item_key(slug, sub["slug"], it)
                prog = _build_item_progress_info(ikey, progress_map, now_iso)
                if prog["status"] == "failed":
                    failed_items += 1
                elif prog["status"] == "passed":
                    passed_items += 1
        result.append({
            "slug": slug,
            "title": mod["title"],
            "icon": mod["icon"],
            "rule_summary": mod["rule_summary"],
            "sub_exercises_count": len(mod["sub_exercises"]),
            "total_items": total_items,
            "passed_items": passed_items,
            "failed_items": failed_items,
            "percent": round((passed_items / total_items) * 100) if total_items else 0,
            "matching_user_words_count": word_counts.get(slug, 0),
        })
    return result


def _build_grammar_full_de(item: dict[str, Any]) -> str:
    if item.get("full_de"):
        return str(item["full_de"]).strip()
    prompt = str(item.get("prompt") or "")
    answer = str(item.get("answer") or "").strip()
    clean = prompt.split("→")[-1].strip() if "→" in prompt else prompt
    if ":" in clean:
        after = clean.split(":", 1)[1].strip()
        if "___" in after:
            clean = after
    clean = re.sub(r"\([^)]*\)", "", clean)
    clean = re.sub(r"\s{2,}", " ", clean).strip()
    if "..." in answer:
        parts = [s.strip() for s in answer.split("...", 1)]
        clean = clean.replace("___", parts[0], 1).replace(
            "___", "" if parts[1] == "—" else parts[1], 1
        )
    elif " / " in answer:
        parts = [s.strip() for s in answer.split(" / ", 1)]
        clean = clean.replace("___", parts[0], 1).replace("___", parts[1], 1)
    else:
        clean = re.sub(r"___(\s*___)?", answer, clean, count=1)
    clean = re.sub(r"\s+([.!?,])", r"\1", clean)
    return re.sub(r"\s{2,}", " ", clean).strip()


def get_grammar_lab_detail(slug: str, smart_sort: bool = True) -> Optional[dict[str, Any]]:
    mod = GRAMMAR_LABS.get(slug)
    if not mod:
        return None
    vocab_matches = get_dictionary_words(module_slug=slug, limit=250)
    progress_map = get_item_progress_map()
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    enriched_subs = []
    for sub in mod.get("sub_exercises", []):
        enriched_items = []
        passed = 0
        failed = 0
        for idx, it in enumerate(sub.get("items", [])):
            ikey = _grammar_item_key(slug, sub["slug"], it)
            prog = _build_item_progress_info(ikey, progress_map, now_iso)
            if prog["status"] == "failed":
                failed += 1
            elif prog["status"] == "passed":
                passed += 1
            enriched_items.append({
                **it,
                "item_key": ikey,
                "orig_index": idx,
                "full_de": _build_grammar_full_de(it),
                "progress": prog,
            })
        if smart_sort:
            enriched_items.sort(key=lambda x: _STATUS_SORT_PRIORITY.get(x["progress"]["status"], 1))
        enriched_subs.append({
            **sub,
            "passed_items": passed,
            "failed_items": failed,
            "items": enriched_items,
        })
    return {
        **mod,
        "smart_sort": smart_sort,
        "sub_exercises": enriched_subs,
        "user_words": vocab_matches["words"],
    }


def compute_word_mastery_map(sync_db_status: bool = False) -> dict[str, dict[str, Any]]:
    """
    Рахує 4-крокове засвоєння кожного слова за review_state (mastery_stage 0..4).
    Слово стає mastered після 4-го кроку й не втрачає статус, коли настав плановий
    повтор (due_at <= now): mastered не скидається в learning, а лише отримує
    needs_refresh=True («✅ Знаю · час повторити»).
    """
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    cards = get_all_cards()
    ex_bundle = build_context_exercises(smart_sort=False)
    exercises = ex_bundle["exercises"]

    with closing(get_connection()) as conn:
        card_hw = {r["id"]: r["headword"] for r in conn.execute("SELECT id, headword FROM cards").fetchall()}
        rs_rows = conn.execute(
            """
            SELECT card_id, mastery_stage, due_at, interval_minutes,
                   last_stage_advance_day, preferred_direction, recall_streak
            FROM review_state
            """
        ).fetchall()

    rs_by_lemma: dict[str, dict[str, Any]] = {}
    for row in rs_rows:
        hw = card_hw.get(row["card_id"])
        if not hw:
            continue
        lemma = normalize_lemma(hw)
        if not lemma:
            continue
        cur = rs_by_lemma.get(lemma)
        row_stage = int(row["mastery_stage"] or 0)
        cur_stage = int(cur["mastery_stage"] or 0) if cur else -1
        if cur is None or row_stage > cur_stage or (
            row_stage == cur_stage and str(row["due_at"] or "") < str(cur["due_at"] or "")
        ):
            rs_by_lemma[lemma] = dict(row)

    word_entries: dict[str, dict[str, Any]] = {}
    for c in cards:
        lemma = normalize_lemma(c["headword"])
        if not lemma:
            continue
        word_entries[lemma] = {
            "lemma": lemma,
            "headword": c["headword"],
            "translation": c["translation"],
            "total_items": 0,
            "passed_items": 0,
            "failed_items": 0,
            "first_fail": None,
            "next_pending": None,
        }

    for ex_key in WORD_MASTERY_EXERCISES:
        for it in exercises.get(ex_key, []):
            raw_hw = it.get("headword") or it.get("answer_headword") or it.get("word_lemma") or ""
            lemma = normalize_lemma(raw_hw)
            if not lemma or lemma not in word_entries:
                # Враховуємо в активному прогресі слів лише слова з активних карток користувача
                continue
            entry = word_entries[lemma]
            entry["total_items"] += 1
            st = it["progress"]["status"]
            jump_target = {
                "kind": "workbench",
                "exercise_key": ex_key,
                "exercise_label": EXERCISE_SHORT_LABELS.get(ex_key, ex_key),
                "item_key": it["item_key"],
            }
            if st == "failed":
                entry["failed_items"] += 1
                if entry["first_fail"] is None:
                    entry["first_fail"] = jump_target
            elif st == "passed":
                entry["passed_items"] += 1
            else:
                if entry["next_pending"] is None:
                    entry["next_pending"] = jump_target

    for lemma, entry in word_entries.items():
        tot = entry["total_items"]
        passed = entry["passed_items"]
        failed = entry["failed_items"]
        rs = rs_by_lemma.get(lemma)
        stage_num = int(rs["mastery_stage"] or 0) if rs else 0
        due_at = str(rs["due_at"] or "") if rs else ""
        interval_minutes = int(rs["interval_minutes"] or 0) if rs else 0
        needs_refresh = bool(stage_num >= 4 and due_at and due_at <= now_iso)

        if tot == 0 and not rs:
            stage_label = "backlog"
        elif failed > 0:
            stage_label = "zashkvar"
        elif stage_num >= 4:
            stage_label = "mastered"
        elif stage_num >= 1 or passed > 0:
            stage_label = "learning"
        else:
            stage_label = "new"

        entry["percent"] = round((stage_num / 4) * 100) if tot else 0
        entry["stage"] = stage_label
        entry["mastery_stage"] = stage_num
        entry["needs_refresh"] = needs_refresh
        entry["due_at"] = due_at
        entry["next_due_at"] = due_at
        entry["interval_minutes"] = interval_minutes
        entry["preferred_direction"] = str(rs["preferred_direction"] or "de_to_uk") if rs else "de_to_uk"
        entry["recall_streak"] = int(rs["recall_streak"] or 0) if rs else 0

        if sync_db_status and (tot > 0 or rs):
            if stage_num >= 4 and failed == 0:
                sync_auto_word_status(lemma, "mastered")
            elif failed > 0 or 1 <= stage_num < 4:
                sync_auto_word_status(lemma, "learning")
            elif rs and stage_num == 0:
                sync_auto_word_status(lemma, "learning")

    return word_entries


def _parse_zashkvar_target(row: dict[str, Any]) -> dict[str, Any]:
    ikey = str(row.get("item_key") or "")
    parts = ikey.split(":")
    if parts[0] == "wb" and len(parts) >= 3:
        ex_key = parts[1]
        return {
            "kind": "workbench",
            "item_key": ikey,
            "exercise_key": ex_key,
            "label": EXERCISE_SHORT_LABELS.get(ex_key, ex_key),
            "word_lemma": row.get("word_lemma", ""),
            "grammar_tag": row.get("grammar_tag", ""),
            "fail_count": int(row.get("fail_count") or 1),
        }
    if parts[0] == "grammar" and len(parts) >= 4:
        mod_slug = parts[1]
        sub_slug = parts[2]
        mod = GRAMMAR_LABS.get(mod_slug) or {}
        sub_title = sub_slug
        snippet = ""
        for s in mod.get("sub_exercises", []):
            if s["slug"] == sub_slug:
                sub_title = s["title"]
                for it in s.get("items", []):
                    if _grammar_item_key(mod_slug, sub_slug, it) == ikey:
                        raw_p = str(it.get("prompt") or "").strip()
                        snippet = raw_p[:64] + ("…" if len(raw_p) > 64 else "")
                        break
                break
        return {
            "kind": "grammar",
            "item_key": ikey,
            "module_slug": mod_slug,
            "sub_slug": sub_slug,
            "label": f"{mod.get('icon', '📚')} {sub_title}",
            "snippet": snippet,
            "word_lemma": row.get("word_lemma", ""),
            "grammar_tag": row.get("grammar_tag", ""),
            "fail_count": int(row.get("fail_count") or 1),
        }
    return {
        "kind": "unknown",
        "item_key": ikey,
        "label": row.get("exercise_type", ""),
        "word_lemma": row.get("word_lemma", ""),
        "grammar_tag": row.get("grammar_tag", ""),
        "fail_count": int(row.get("fail_count") or 1),
    }


def get_progress_dashboard() -> dict[str, Any]:
    review_due_count = get_review_due_count()
    zashkvar_count = get_weak_items_count()
    weak_rows = get_weak_items_list(limit=30)
    zashkvars = [_parse_zashkvar_target(r) for r in weak_rows]

    word_map = compute_word_mastery_map(sync_db_status=False)
    active_words = sorted(
        [w for w in word_map.values() if w["total_items"] > 0],
        key=lambda x: (0 if x["failed_items"] > 0 else (1 if x["stage"] != "mastered" else 2), -x["failed_items"], x["headword"].lower()),
    )

    labs = get_grammar_labs_overview()
    grammar_total = sum(m["total_items"] for m in labs)
    grammar_passed = sum(m["passed_items"] for m in labs)
    grammar_failed = sum(m["failed_items"] for m in labs)
    grammar_started_modules = sum(
        1 for m in labs if (m.get("passed_items", 0) + m.get("failed_items", 0)) > 0
    )

    return {
        "review_due_count": review_due_count,
        "zashkvar_count": zashkvar_count,
        "zashkvars": zashkvars[:15],
        "words_active_count": len(active_words),
        "words_mastered_count": sum(1 for w in active_words if w["stage"] == "mastered"),
        "words_zashkvar_count": sum(1 for w in active_words if w["failed_items"] > 0),
        "word_mastery": active_words,
        "grammar_total_items": grammar_total,
        "grammar_passed_items": grammar_passed,
        "grammar_failed_items": grammar_failed,
        "grammar_started_modules_count": grammar_started_modules,
        "grammar_total_modules": len(labs),
    }
