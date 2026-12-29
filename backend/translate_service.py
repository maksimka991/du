"""Легкий безкоштовний автопереклад DE → UK для популярних речень Tatoeba без українського тексту.

Переклад викликається лише один раз під час активації слова й назавжди зберігається
в таблиці `sentences.uk` локальної SQLite-бази разом із міткою `uk_source = 'auto'`.
Запити виконуються паралельно з коротким таймаутом (2.5 с), тож в офлайні не
блокують інтерфейс і безпечно повертають порожній рядок (чернетка з EN-підказкою).
"""

from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import json
import os
import threading
import urllib.parse
import urllib.request
from typing import Any

_TRANSLATE_CACHE: OrderedDict[str, str] = OrderedDict()
_TRANSLATE_CACHE_MAX = 512
_CACHE_LOCK = threading.Lock()


def translate_de_to_uk(text: str, *, timeout: float = 2.5) -> str:
    """Перекладає німецьке речення українською через безкоштовний Google Translate endpoint."""
    clean = (text or "").strip()
    if not clean:
        return ""
    if os.getenv("DU_DISABLE_AUTO_TRANSLATE", "").strip().lower() in {"1", "true", "yes"}:
        return ""

    with _CACHE_LOCK:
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
        with _CACHE_LOCK:
            _TRANSLATE_CACHE[clean] = translated
            while len(_TRANSLATE_CACHE) > _TRANSLATE_CACHE_MAX:
                _TRANSLATE_CACHE.popitem(last=False)
    return translated


def fill_missing_uk_translations(
    sentences: list[dict[str, Any]],
    *,
    timeout: float = 2.5,
) -> list[dict[str, Any]]:
    """Паралельно заповнює відсутній український переклад без зміни готових пар Tatoeba."""
    enriched: list[dict[str, Any]] = [dict(item) for item in sentences]
    missing_indices: list[int] = []
    for idx, copy in enumerate(enriched):
        if (copy.get("uk") or "").strip():
            copy.setdefault("uk_source", "tatoeba")
        elif (copy.get("de") or "").strip():
            missing_indices.append(idx)

    if not missing_indices:
        return enriched

    def _run_one(idx: int) -> tuple[int, str]:
        return idx, translate_de_to_uk(enriched[idx]["de"], timeout=timeout)

    if len(missing_indices) == 1:
        idx, uk = _run_one(missing_indices[0])
        if uk:
            enriched[idx]["uk"] = uk
            enriched[idx]["uk_auto_translated"] = True
            enriched[idx]["uk_source"] = "auto"
        return enriched

    with ThreadPoolExecutor(max_workers=min(3, len(missing_indices))) as pool:
        for idx, uk in pool.map(_run_one, missing_indices):
            if uk:
                enriched[idx]["uk"] = uk
                enriched[idx]["uk_auto_translated"] = True
                enriched[idx]["uk_source"] = "auto"
    return enriched
