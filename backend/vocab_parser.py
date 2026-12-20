import re
from pathlib import Path
from typing import Any

DATE_RE = re.compile(r"^(\d{2})\.(\d{2})\.(\d{2})$")
CYRILLIC_RE = re.compile(r"[А-ЯІЇЄҐа-яіїєґ]")
LATIN_RE = re.compile(r"[A-Za-zÄÖÜäöüß]")

CONNECTORS = {
    "denn": {"word_order": "pos_0", "group": "reason"},
    "aber": {"word_order": "pos_0", "group": "contrast"},
    "danach": {"word_order": "pos_1_inversion", "group": "time"},
    "deshalb": {"word_order": "pos_1_inversion", "group": "consequence"},
    "trotzdem": {"word_order": "pos_1_inversion", "group": "contrast"},
    "nämlich": {"word_order": "mittelfeld", "group": "reason"},
    "obwohl": {"word_order": "subordinate_end", "group": "contrast"},
    "weil": {"word_order": "subordinate_end", "group": "reason"},
    "da": {"word_order": "subordinate_end", "group": "reason"},
    "bevor": {"word_order": "subordinate_end", "group": "time"},
    "wenn": {"word_order": "subordinate_end", "group": "condition_time"},
    "als": {"word_order": "subordinate_end", "group": "time"},
    "damit": {"word_order": "subordinate_end", "group": "purpose"},
}

ADVERBS = {
    "nur", "immer", "früh", "spät", "später", "manchmal", "gerade",
    "noch einmal", "wahrscheinlich", "zurzeit", "ziemlich", "wirklich",
    "sofort", "gemeinsam", "sicher nicht", "bald", "circa (ca.)", "circa",
    "los", "leider", "oben", "unten", "heimlich", "links", "rechts", "wie",
    "offenbar", "echt", "meistens", "normalerweise", "übermorgen", "weit",
    "draußen", "letztes Jahr",
}

SEPARABLE_PREFIXES = (
    "auf", "zu", "an", "aus", "ab", "ein", "mit", "vor", "weg", "los", "weiter", "zurück",
)
INSEPARABLE_PREFIXES = ("be", "emp", "ent", "er", "ge", "miss", "ver", "zer", "über")

STRONG_VERBS_KNOWN = {
    "fahren", "stehen", "liegen", "brechen", "raten", "geben", "helfen",
    "vergessen", "öffnen", "teilnehmen", "losfahren", "aufstehen", "aufwachen",
    "werden", "genießen", "fernsehen", "abbiegen", "schießen", "stinken",
    "gefallen", "schließen", "halten", "sich streiten", "sich waschen",
    "sich anziehen", "sich ausziehen", "sich treffen", "sich sehen",
    "gleiten", "verstehen", "sprechen", "kommen", "lesen", "finden", "nehmen",
}

WECHSEL_WORDS = {
    "stellen", "stehen", "liegen", "legen", "die Straße", "die Tür",
    "die Niederlande", "der Strand", "der Bauernhof", "die Kreuzung",
    "die Ampel", "die Haltestelle", "links abbiegen", "rechts abbiegen",
}


def clean_spoken_lemma(headword: str) -> str:
    """Повертає чистий німецький текст для озвучки TTS без службових позначок."""
    text = headword.strip()
    # Прибираємо розділювач префікса "|": "ab|hängen" -> "abhängen"
    text = text.replace("|", "")
    # Розкриваємо скорочення рекції: "s. ärgern" -> "sich ärgern"
    text = re.sub(r"^\(s\.\)\s*", "", text)
    text = re.sub(r"^s\.\s+", "sich ", text)
    # Прибираємо плейсхолдери etw / jdn / jdm на початку
    text = re.sub(r"^(etw|jdn|jdm)\s+", "", text, flags=re.IGNORECASE)
    # Прибираємо граматичні примітки в дужках: (Pl.), (hat ...), (ist ...), (auf + Akk.)
    text = re.sub(r"\([^)]*\)", "", text).strip()
    # Прибираємо керування типу "+ Dat.", "+ Akkusativ"
    text = re.sub(r"\+\s*(Nom\.?|Nominativ|Dat\.?|Dativ|Akk\.?|Akkusativ|Gen\.?|Genitiv).*", "", text, flags=re.IGNORECASE).strip()
    # Прибираємо позначки множини після коми: "der Bahnhof, -¨e", "der Anwalt, die Anwälte", "der Löffel, ="
    if "," in text and not text.endswith(("!", "?", ".")):
        first_part = text.split(",", 1)[0].strip()
        if first_part:
            text = first_part
    # Прибираємо слеш-варіанти для чистого читання: "Bescheid sagen / geben" -> "Bescheid sagen"
    if " / " in text:
        text = text.split(" / ", 1)[0].strip()
    text = re.sub(r"\s{2,}", " ", text).strip(" ·—-")
    return text or headword.strip()


def normalize_lemma(headword: str) -> str:
    """Канонічна лема для унікального ключа у таблиці words."""
    base = clean_spoken_lemma(headword)
    return base


def classify_entry(display_de: str, lemma: str) -> tuple[str, str, str, dict[str, Any], list[str]]:
    """Визначає (pos, gender, plural, morphology_dict, module_slugs)."""
    raw = display_de.strip()
    low = lemma.lower()
    modules: list[str] = []
    morph: dict[str, Any] = {}
    gender = ""
    plural = ""

    # 1. Питальні слова
    if raw.endswith("?"):
        modules.append("questions")
        return "question", "", "", {"raw": raw}, modules

    # 2. Сполучники / слова-зв'язки
    if low in CONNECTORS:
        info = CONNECTORS[low]
        modules.append("connectors")
        return "connector", "", "", info, modules

    # 3. Іменники з артиклем der / die / das
    noun_match = re.match(r"^(der|die|das)\s+([A-ZÄÖÜ][A-Za-zÄÖÜäöüß\-]+)(.*)$", raw)
    if noun_match and not re.search(r"\s+[a-zäöüß]+\s*$", lemma):
        art, noun_word, tail = noun_match.groups()
        is_pl = "(Pl.)" in raw or noun_word in {
            "Ferien", "Nachkommen", "Vorfahren", "Haushaltsgeräte",
            "Süßigkeiten", "Klammern", "Schwiegereltern", "Niederlande",
        }
        gender = "pl" if is_pl else {"der": "m", "die": "f", "das": "n"}[art]
        tail_clean = tail.strip(" ,")
        if tail_clean and not tail_clean.startswith("("):
            plural = tail_clean
        morph = {"article": art, "noun": noun_word, "plural_hint": plural, "plural_only": is_pl}
        modules.append("articles")
        if f"{art} {noun_word}" in WECHSEL_WORDS:
            modules.append("wechsel")
        return "noun", gender, plural, morph, modules

    # 4. Прислівники
    if low in ADVERBS or raw in ADVERBS:
        if low in {"danach", "offenbar", "leider", "deshalb"}:
            modules.append("connectors")
        return "adv", "", "", {}, modules

    # 5. Дієслова (включно зі зворотними sich ... та з керуванням + Dat / auf + Akk)
    is_reflexive = low.startswith("sich ")
    has_rektion = bool(re.search(r"\+\s*(Dat|Akk)|auf\s*\+|an\s*\+|von\s*\+|um\s*\+", raw, re.IGNORECASE))
    words_in_lemma = lemma.split()

    is_single_verb = (
        len(words_in_lemma) == 1
        and low[0].islower()
        and (low.endswith(("en", "eln", "ern", "tun")) or low == "sein")
    )
    is_refl_verb = (
        is_reflexive
        and len(words_in_lemma) == 2
        and words_in_lemma[1].endswith(("en", "eln", "ern"))
    )

    if is_single_verb or is_refl_verb:
        verb_core = words_in_lemma[1] if is_refl_verb else words_in_lemma[0]
        if is_reflexive:
            modules.append("reflexive")
            morph["is_reflexive"] = True
        if has_rektion or verb_core in {"helfen", "danken", "gehören", "gefallen", "passen", "schmecken", "antworten", "gratulieren", "zuhören", "glauben", "wehtun", "warten", "träumen"}:
            modules.append("rektion")
            morph["rektion_raw"] = raw
        if lemma in STRONG_VERBS_KNOWN or verb_core in STRONG_VERBS_KNOWN:
            modules.append("strong_verbs")
            morph["verb_class"] = "strong"
        if verb_core in {"können", "müssen", "dürfen", "sollen", "wollen", "mögen", "möchten"}:
            modules.append("modals")
            morph["verb_class"] = "modal"
        if any(verb_core.startswith(p) and len(verb_core) > len(p) + 2 for p in SEPARABLE_PREFIXES):
            modules.append("prefixes")
            morph["prefix_type"] = "trennbar"
        elif any(verb_core.startswith(p) and len(verb_core) > len(p) + 2 for p in INSEPARABLE_PREFIXES):
            modules.append("prefixes")
            morph["prefix_type"] = "untrennbar"
        if verb_core in WECHSEL_WORDS:
            modules.append("wechsel")
        return "verb", "", "", morph, modules

    # 6. Сталі фрази / речення / колокації
    if len(words_in_lemma) >= 2 or raw.endswith((".", "!")):
        if is_reflexive:
            modules.append("reflexive")
        if has_rektion:
            modules.append("rektion")
        if lemma in WECHSEL_WORDS:
            modules.append("wechsel")
        return "phrase", "", "", {"phrase": raw}, modules

    # 7. Прикметники
    return "adj", "", "", {}, modules


def parse_vocabulary_text(content: str) -> list[dict[str, Any]]:
    """
    Надійно розбирає файл user_vocabulary_full.txt із датами, табами, тире
    та дворядковими записами (де німецьке слово на одному рядку, а переклад на наступному).
    """
    lines = [line.strip() for line in content.splitlines()]
    current_date = ""
    entries: list[dict[str, Any]] = []
    idx = 0

    while idx < len(lines):
        line = lines[idx]
        idx += 1
        if not line:
            continue

        date_m = DATE_RE.match(line)
        if date_m:
            day, month, year = date_m.groups()
            current_date = f"20{year}-{month}-{day}"
            continue

        de_part = ""
        uk_part = ""

        if "\t" in line:
            parts = [p.strip() for p in line.split("\t") if p.strip()]
            if len(parts) >= 2:
                de_part, uk_part = parts[0], " · ".join(parts[1:])
            elif len(parts) == 1:
                de_part = parts[0]
        elif " — " in line:
            de_part, uk_part = [p.strip() for p in line.split(" — ", 1)]
        elif "  " in line and CYRILLIC_RE.search(line) and LATIN_RE.search(line):
            m = re.match(r"^([^\u0400-\u04FF]+?)\s{2,}([\u0400-\u04FF].*)$", line)
            if m:
                de_part, uk_part = m.group(1).strip(), m.group(2).strip()

        # Якщо рядок містить тільки німецьку частину, перевіряємо наступний непорожній рядок на кирилицю
        if not de_part and LATIN_RE.search(line) and not CYRILLIC_RE.search(line):
            de_part = line

        if de_part and not uk_part:
            lookahead = idx
            while lookahead < len(lines) and not lines[lookahead]:
                lookahead += 1
            if lookahead < len(lines):
                next_line = lines[lookahead]
                if CYRILLIC_RE.search(next_line) and not DATE_RE.match(next_line) and "\t" not in next_line:
                    uk_part = next_line
                    idx = lookahead + 1

        if not de_part or not uk_part:
            continue

        lemma = normalize_lemma(de_part)
        spoken = clean_spoken_lemma(de_part)
        pos, gender, plural, morph, modules = classify_entry(de_part, lemma)

        entries.append(
            {
                "lemma": lemma,
                "display_headword": de_part,
                "spoken_lemma": spoken,
                "translation": uk_part,
                "pos": pos,
                "gender": gender,
                "plural": plural,
                "lesson_date": current_date,
                "morphology": morph,
                "modules": modules,
            }
        )

    return entries


def parse_strong_verbs_text(content: str) -> list[dict[str, Any]]:
    """
    Парсить data/vocab/strong_verbs.txt (5 колонок через Tab):
    Infinitiv | Präsens | Präteritum | Perfekt | Переклад
    """
    entries: list[dict[str, Any]] = []
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("\t")]
        if len(parts) < 5:
            continue
        infinitiv, praesens, praeteritum, perfekt, translation = parts[:5]
        is_modal = infinitiv in {"dürfen", "können", "mögen", "müssen", "sollen", "wollen"}
        aux = "sein" if perfekt.startswith("ist ") else "haben"
        spoken = clean_spoken_lemma(infinitiv)
        lemma = infinitiv if "(" in infinitiv else spoken
        modules = ["strong_verbs"]
        if is_modal:
            modules.append("modals")
        # Виявляємо відокремлювані дієслова (якщо у Präsens є хвостик після дієслова)
        p_tokens = praesens.split()
        is_sep = len(p_tokens) >= 3 and p_tokens[-1] not in {"dabei", "recht", "spazieren", "stehen", "übrig", "zu"}
        if is_sep:
            modules.append("prefixes")

        morph: dict[str, Any] = {
            "verb_class": "modal" if is_modal else "strong",
            "praesens_er": praesens,
            "praeteritum": praeteritum,
            "perfekt": perfekt,
            "perfekt_aux": aux,
        }
        if is_sep:
            morph["prefix_type"] = "trennbar"
        popup = {
            "type": "verb",
            "infinitive": spoken,
            "praesens": praesens,
            "praeteritum": praeteritum,
            "perfekt": perfekt,
            "note": f"4 форми: {spoken} · {praesens} · {praeteritum} · {perfekt}",
        }
        entries.append(
            {
                "lemma": lemma,
                "display_headword": infinitiv,
                "spoken_lemma": spoken,
                "translation": translation,
                "pos": "verb",
                "gender": "",
                "plural": "",
                "lesson_date": "",
                "morphology": morph,
                "popup": popup,
                "modules": modules,
            }
        )
    return entries


def parse_preposition_verbs_text(content: str) -> list[dict[str, Any]]:
    """
    Парсить data/vocab/preposition_verbs.txt (3 колонки через Tab):
    Pattern (Infinitiv + Prep + Kasus) | Example DE | Переклад
    """
    entries: list[dict[str, Any]] = []
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("\t")]
        if len(parts) < 3:
            continue
        pattern, example_de, translation = parts[:3]
        is_refl = pattern.startswith(("s. ", "sich ", "(s.) "))
        is_sep = "|" in pattern
        m = re.match(r"^(.*?)\s+([a-zäöüß]+)\s*\+\s*(Nom|Akk|Dat)\s*$", pattern, flags=re.IGNORECASE)
        prep = m.group(2).lower() if m else ""
        kasus = m.group(3).capitalize() if m else ""
        raw_verb_part = m.group(1) if m else pattern
        base_verb = clean_spoken_lemma(raw_verb_part)
        display_clean = pattern.replace("|", "")
        lemma = f"{base_verb} ({prep} + {kasus})" if prep and kasus else base_verb
        spoken = base_verb

        modules = ["rektion"]
        if is_refl:
            modules.append("reflexive")
            modules.append("pronouns")
        if is_sep:
            modules.append("prefixes")

        morph: dict[str, Any] = {
            "rektion_pattern": display_clean,
            "preposition": prep,
            "case": kasus,
            "example_de": example_de,
            "is_reflexive": is_refl,
        }
        if is_sep:
            morph["prefix_type"] = "trennbar"
        popup = {
            "type": "verb",
            "infinitive": base_verb,
            "praesens": "",
            "praeteritum": "",
            "perfekt": "",
            "note": f"Приклад: {example_de}",
            "constructions": [
                {"pattern": display_clean, "meaning": translation}
            ],
        }
        entries.append(
            {
                "lemma": lemma,
                "display_headword": display_clean,
                "spoken_lemma": spoken,
                "translation": translation,
                "pos": "verb",
                "gender": "",
                "plural": "",
                "lesson_date": "",
                "morphology": morph,
                "popup": popup,
                "modules": modules,
            }
        )
    return entries


def load_default_vocab_file(vocab_path: Path) -> list[dict[str, Any]]:
    if not vocab_path.is_file():
        return []
    text = vocab_path.read_text(encoding="utf-8")
    if vocab_path.name == "strong_verbs.txt":
        return parse_strong_verbs_text(text)
    if vocab_path.name == "preposition_verbs.txt":
        return parse_preposition_verbs_text(text)
    return parse_vocabulary_text(text)
