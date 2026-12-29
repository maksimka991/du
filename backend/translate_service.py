"""Легкий безкоштовний автопереклад DE → UK для популярних речень Tatoeba без українського тексту.

Переклад викликається лише один раз під час активації слова й назавжди зберігається
в таблиці `sentences.uk` локальної SQLite-бази. При відсутності мережі безпечно
повертає порожній рядок (користувач може підтвердити переклад у чернетці).
"""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from collections import OrderedDict
from typing import Any

_TRANSLATE_CACHE: OrderedDict[str, str] = OrderedDict()
_TRANSLATE_CACHE_MAX = 512


def translate_de_to_uk(text: str, *, timeout: float = 6.0) -> str:
    """Перекладає німецьке речення українською через безкоштовний Google Translate endpoint."""
    clean = (text or "").strip()
    if not clean:
        return ""
    if os.getenv("DU_DISABLE_AUTO_TRANSLATE", "").strip().lower() in {"1", "true", "yes"}:
        return ""

    cached = _TRANSLATE_CACHE.get(clean)
    if cached is not None:
        _TRANSLATE_CACHE.move_to_end(clean)
        return cached

    url = "https://translate.googleapis.com/translate_a/single?" + urllib.parse.urlencode(
        {
            "client": "gtx",
            "sl": "de",
            "tl": "uk",
            "dt": "t",
            "q": clean,
        }
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        translated = "".join(
            str(part[0])
            for part in (payload[0] or [])
            if isinstance(part, list) and part and part[0]
        ).strip()
    except Exception:
        return ""

    if translated:
        _TRANSLATE_CACHE[clean] = translated
        while len(_TRANSLATE_CACHE) > _TRANSLATE_CACHE_MAX:
            _TRANSLATE_CACHE.popitem(last=False)
    return translated


def fill_missing_uk_translations(sentences: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Заповнює відсутній український переклад для списку речень без зміни готових пар Tatoeba."""
    enriched: list[dict[str, Any]] = []
    for item in sentences:
        copy = dict(item)
        if not (copy.get("uk") or "").strip() and (copy.get("de") or "").strip():
            uk = translate_de_to_uk(copy["de"])
            if uk:
                copy["uk"] = uk
                copy["uk_auto_translated"] = True
        enriched.append(copy)
    return enriched
