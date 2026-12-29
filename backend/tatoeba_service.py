"""Offline Tatoeba corpus importer and FTS5 search engine with popularity & <= B1 filtering.

Stores a dedicated SQLite FTS5 database in ``DATA_DIR / "tatoeba.db"`` (gitignored)
so it never touches or bloats ``du_learning.db``.
"""

from __future__ import annotations

import bz2
import math
import re
import sqlite3
import tarfile
import urllib.request
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple
from urllib.parse import quote

from backend.storage import DATA_DIR, prepare_storage

TATOEBA_DB_PATH = DATA_DIR / "tatoeba.db"
TATOEBA_CACHE_DIR = DATA_DIR / "tatoeba_cache"

TATOEBA_URLS = {
    "deu": "https://downloads.tatoeba.org/exports/per_language/deu/deu_sentences.tsv.bz2",
    "ukr": "https://downloads.tatoeba.org/exports/per_language/ukr/ukr_sentences.tsv.bz2",
    "eng": "https://downloads.tatoeba.org/exports/per_language/eng/eng_sentences.tsv.bz2",
    "links": "https://downloads.tatoeba.org/exports/links.tar.bz2",
}

LEVEL_ORDER = {"A1": 1, "A2": 2, "B1": 3, "B2+": 4}

# Literary / formal B2-C2 markers that should be filtered out for <= B1 learners
B2_PLUS_MARKERS = {
    "obgleich",
    "wenngleich",
    "insofern",
    "demzufolge",
    "nichtsdestotrotz",
    "infolgedessen",
    "wohigegen",
    "wohingegen",
    "zumal",
    "geschweige",
    "mithin",
    "ferner",
    "indessen",
    "gleichwohl",
    "keineswegs",
    "diesbezüglich",
    "dementsprechend",
    "nichtsdestoweniger",
    "unbeschadet",
    "ungeachtet",
    "vorausgesetzt",
    "sofern",
    "hingegen",
    "somit",
    "folglich",
    "gewissermaßen",
    "beziehungsweise",
}

# Sentences with generic Tatoeba placeholder names get a gentle ranking penalty
PLACEHOLDER_NAMES_RE = re.compile(r"\b(Tom|Toms|Maria|Marias|Mary|Marys|Sami|Samis|Layla)\b")
# Pre-1996 German spelling penalty so modern "dass / muss / wusste" ranks ahead
OLD_SPELLING_RE = re.compile(
    r"\b(daß|muß|mußt|mußte|mußten|wußte|wußten|läßt|paßt|faßt|haßt|fluß|schluß|kuß|nuß|bißchen|bewußt)\b",
    re.IGNORECASE,
)

WORD_TOKEN_RE = re.compile(r"[A-Za-zÄÖÜäöüß]+")
BAD_CHARS_RE = re.compile(r"(https?://|www\.|[@#\[\]{}<>|\\=_^~*])")
ARTICLE_PREFIX_RE = re.compile(r"^(der|die|das|ein|eine|einen|einem|einer)\s+", re.IGNORECASE)
REKTION_CLEAN_RE = re.compile(r"\s*\+\s*(Akk\.?|Dat\.?|Gen\.?|Akkusativ|Dativ|Genitiv)\b.*", re.IGNORECASE)


def estimate_cefr_level(text: str, word_count: Optional[int] = None, popularity: int = 0) -> str:
    """Fast, deterministic CEFR complexity estimate for German sentences (A1, A2, B1, B2+)."""
    tokens = WORD_TOKEN_RE.findall(text)
    wc = word_count if word_count is not None else len(tokens)
    if wc == 0:
        return "B2+"

    lower_tokens = [t.lower() for t in tokens]
    if any(t in B2_PLUS_MARKERS for t in lower_tokens):
        return "B2+"

    # Reject overly formal / literary structures (semicolon, double quotes dialogue, very long)
    if ";" in text or wc > 15 or len(text) > 115:
        return "B2+"

    max_word_len = max(len(t) for t in tokens)
    avg_word_len = sum(len(t) for t in tokens) / wc
    commas = text.count(",")

    # Konjunktiv I / complex passive markers
    lower_text = text.lower()
    if " worden" in lower_text or " würden " in lower_text and commas >= 2:
        return "B2+"

    if max_word_len >= 19 or commas >= 3 or avg_word_len > 8.2:
        return "B2+"

    if wc <= 7 and commas == 0 and max_word_len <= 13 and avg_word_len <= 6.5:
        return "A1"

    if wc <= 11 and commas <= 1 and max_word_len <= 16 and avg_word_len <= 7.4:
        return "A2"

    return "B1"


def is_clean_german_sentence(text: str) -> bool:
    """Reject noisy, fragment, or non-everyday Tatoeba lines during import."""
    t = text.strip()
    if not t or len(t) < 8 or len(t) > 135:
        return False
    if BAD_CHARS_RE.search(t):
        return False
    # Must end with normal sentence punctuation
    if t[-1] not in ".!?":
        return False
    # Skip sentences with lots of digits (years, math, lists)
    if sum(ch.isdigit() for ch in t) > 2:
        return False
    words = WORD_TOKEN_RE.findall(t)
    if len(words) < 3 or len(words) > 18:
        return False
    return True


def init_tatoeba_db(db_path: Optional[Path] = None) -> sqlite3.Connection:
    prepare_storage()
    target = db_path or TATOEBA_DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target))
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS deu_sentences (
            id INTEGER PRIMARY KEY,
            text TEXT NOT NULL,
            word_count INTEGER NOT NULL,
            char_len INTEGER NOT NULL,
            popularity INTEGER NOT NULL DEFAULT 0,
            has_uk INTEGER NOT NULL DEFAULT 0,
            level_est TEXT NOT NULL,
            uk_text TEXT NOT NULL DEFAULT '',
            en_text TEXT NOT NULL DEFAULT ''
        );

        CREATE INDEX IF NOT EXISTS idx_deu_pop ON deu_sentences(popularity DESC);
        CREATE INDEX IF NOT EXISTS idx_deu_lvl_pop ON deu_sentences(level_est, popularity DESC);

        CREATE VIRTUAL TABLE IF NOT EXISTS deu_fts USING fts5(
            text,
            content='deu_sentences',
            content_rowid='id',
            tokenize='unicode61 remove_diacritics 0'
        );
        """
    )
    return conn


def get_tatoeba_status(db_path: Optional[Path] = None) -> Dict[str, Any]:
    target = db_path or TATOEBA_DB_PATH
    if not target.exists():
        return {
            "ready": False,
            "total_sentences": 0,
            "with_uk": 0,
            "with_en": 0,
            "b1_or_lower": 0,
            "built_at": None,
            "db_size_mb": 0.0,
        }
    try:
        ro_uri = f"file:{quote(target.resolve().as_posix(), safe='/:')}?mode=ro"
        with closing(sqlite3.connect(ro_uri, uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            meta = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM meta").fetchall()}
            total = conn.execute("SELECT COUNT(*) FROM deu_sentences").fetchone()[0]
            with_uk = conn.execute("SELECT COUNT(*) FROM deu_sentences WHERE has_uk = 1").fetchone()[0]
            with_en = conn.execute("SELECT COUNT(*) FROM deu_sentences WHERE en_text != ''").fetchone()[0]
            b1_or_lower = conn.execute(
                "SELECT COUNT(*) FROM deu_sentences WHERE level_est IN ('A1', 'A2', 'B1')"
            ).fetchone()[0]
        return {
            "ready": total > 0,
            "total_sentences": total,
            "with_uk": with_uk,
            "with_en": with_en,
            "b1_or_lower": b1_or_lower,
            "built_at": meta.get("built_at"),
            "db_size_mb": round(target.stat().st_size / (1024 * 1024), 2),
        }
    except sqlite3.Error:
        return {
            "ready": False,
            "total_sentences": 0,
            "with_uk": 0,
            "with_en": 0,
            "b1_or_lower": 0,
            "built_at": None,
            "db_size_mb": 0.0,
        }


def download_tatoeba_exports(
    cache_dir: Optional[Path] = None,
    include_eng: bool = True,
    force: bool = False,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Dict[str, Path]:
    """Download official Tatoeba bz2 exports into ``cache_dir`` if not already cached."""
    cdir = cache_dir or TATOEBA_CACHE_DIR
    cdir.mkdir(parents=True, exist_ok=True)
    keys = ["deu", "ukr", "links"] + (["eng"] if include_eng else [])
    paths: Dict[str, Path] = {}

    for key in keys:
        url = TATOEBA_URLS[key]
        filename = url.rsplit("/", 1)[-1]
        dest = cdir / filename
        paths[key] = dest
        if dest.exists() and dest.stat().st_size > 0 and not force:
            if progress_cb:
                progress_cb(f"cached {filename} ({dest.stat().st_size / 1024 / 1024:.1f} MB)")
            continue
        if progress_cb:
            progress_cb(f"downloading {filename}...")
        tmp = dest.with_suffix(dest.suffix + ".part")
        req = urllib.request.Request(url, headers={"User-Agent": "DeutschImKontext/0.4"})
        with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, "wb") as out:
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                out.write(chunk)
        tmp.replace(dest)
        if progress_cb:
            progress_cb(f"downloaded {filename} ({dest.stat().st_size / 1024 / 1024:.1f} MB)")
    return paths


def _open_tsv_lines(path: Path) -> Iterable[str]:
    if str(path).endswith(".bz2"):
        with bz2.open(path, "rt", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                yield line
    else:
        with open(path, "rt", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                yield line


def _iter_links_pairs(links_path: Path) -> Iterable[Tuple[int, int]]:
    """Stream (src_id, dst_id) pairs from links.tar.bz2 or plain links.csv."""
    if str(links_path).endswith(".tar.bz2"):
        with tarfile.open(links_path, "r:bz2") as tf:
            member = next((m for m in tf.getmembers() if m.isfile()), None)
            if not member:
                return
            fh = tf.extractfile(member)
            if fh is None:
                return
            for raw in fh:
                parts = raw.split(b"\t")
                if len(parts) >= 2:
                    try:
                        yield int(parts[0]), int(parts[1])
                    except ValueError:
                        continue
    elif str(links_path).endswith(".bz2"):
        with bz2.open(links_path, "rb") as fh:
            for raw in fh:
                parts = raw.split(b"\t")
                if len(parts) >= 2:
                    try:
                        yield int(parts[0]), int(parts[1])
                    except ValueError:
                        continue
    else:
        with open(links_path, "rb") as fh:
            for raw in fh:
                parts = raw.split(b"\t")
                if len(parts) >= 2:
                    try:
                        yield int(parts[0]), int(parts[1])
                    except ValueError:
                        continue


def build_tatoeba_index_from_files(
    deu_path: Path,
    ukr_path: Optional[Path] = None,
    eng_path: Optional[Path] = None,
    links_path: Optional[Path] = None,
    db_path: Optional[Path] = None,
    min_popularity: int = 1,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Build (or rebuild) the local Tatoeba SQLite FTS5 index from TSV/links files."""
    if progress_cb:
        progress_cb("loading German sentences...")
    deu_map: Dict[int, str] = {}
    for line in _open_tsv_lines(deu_path):
        parts = line.rstrip("\r\n").split("\t")
        if len(parts) < 3:
            continue
        text = parts[2].strip()
        if not is_clean_german_sentence(text):
            continue
        try:
            sid = int(parts[0])
        except ValueError:
            continue
        deu_map[sid] = text

    ukr_map: Dict[int, str] = {}
    if ukr_path and ukr_path.exists():
        if progress_cb:
            progress_cb("loading Ukrainian sentences...")
        for line in _open_tsv_lines(ukr_path):
            parts = line.rstrip("\r\n").split("\t")
            if len(parts) >= 3:
                try:
                    ukr_map[int(parts[0])] = parts[2].strip()
                except ValueError:
                    continue

    eng_map: Dict[int, str] = {}
    if eng_path and eng_path.exists():
        if progress_cb:
            progress_cb("loading English sentences...")
        for line in _open_tsv_lines(eng_path):
            parts = line.rstrip("\r\n").split("\t")
            if len(parts) >= 3:
                try:
                    eng_map[int(parts[0])] = parts[2].strip()
                except ValueError:
                    continue

    popularity: Dict[int, int] = {}
    uk_best: Dict[int, str] = {}
    en_best: Dict[int, str] = {}

    if links_path and links_path.exists():
        if progress_cb:
            progress_cb("streaming links.csv for popularity & translations...")
        for src, dst in _iter_links_pairs(links_path):
            if src in deu_map:
                popularity[src] = popularity.get(src, 0) + 1
                if dst in ukr_map:
                    cand = ukr_map[dst]
                    prev = uk_best.get(src)
                    if prev is None or len(cand) < len(prev):
                        uk_best[src] = cand
                elif dst in eng_map and src not in en_best:
                    en_best[src] = eng_map[dst]

    target = db_path or TATOEBA_DB_PATH
    tmp_db = target.with_suffix(".db.building")
    if tmp_db.exists():
        tmp_db.unlink()

    if progress_cb:
        progress_cb("writing SQLite + FTS5 index...")
    conn = init_tatoeba_db(tmp_db)
    conn.execute("PRAGMA synchronous = OFF;")
    conn.execute("PRAGMA journal_mode = MEMORY;")

    rows: List[Tuple[int, str, int, int, int, int, str, str, str]] = []
    for sid, text in deu_map.items():
        pop = popularity.get(sid, 0)
        if pop < min_popularity:
            continue
        uk = uk_best.get(sid, "")
        en = en_best.get(sid, "")
        wc = len(WORD_TOKEN_RE.findall(text))
        lvl = estimate_cefr_level(text, word_count=wc, popularity=pop)
        rows.append((sid, text, wc, len(text), pop, 1 if uk else 0, lvl, uk, en))

    with conn:
        conn.executemany(
            """
            INSERT INTO deu_sentences (id, text, word_count, char_len, popularity, has_uk, level_est, uk_text, en_text)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        conn.execute("INSERT INTO deu_fts(deu_fts) VALUES('rebuild');")
        built_at = datetime.now(timezone.utc).isoformat()
        conn.executemany(
            "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
            [
                ("built_at", built_at),
                ("total_raw_deu", str(len(deu_map))),
                ("indexed_deu", str(len(rows))),
            ],
        )
    conn.close()

    # Atomically swap built DB into place
    tmp_db.replace(target)
    if progress_cb:
        progress_cb(f"done: {len(rows)} sentences indexed in {target.name}")
    return get_tatoeba_status(target)


def _extract_search_terms(
    query: str,
    extra_forms: Optional[Sequence[str]] = None,
    preposition: Optional[str] = None,
) -> Tuple[List[str], Optional[str]]:
    """Normalize a German word/expression into FTS5 search terms + optional required preposition."""
    cleaned = query.strip()
    cleaned = REKTION_CLEAN_RE.sub("", cleaned)
    cleaned = re.sub(r"\(.*?\)", "", cleaned).strip()
    cleaned = ARTICLE_PREFIX_RE.sub("", cleaned).strip()
    cleaned = re.sub(r"^\(s\.\)\s*", "", cleaned, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"^(?:sich|s\.)\s+", "", cleaned, flags=re.IGNORECASE).strip()
    # Займенникові плейсхолдери у фразах: "jemanden zum Wahnsinn bringen" -> "zum Wahnsinn bringen"
    cleaned = re.sub(
        r"(?<![A-Za-zÄÖÜäöüß])(?:jemanden|jemandem|jemand|etwas|jdn|jdm|etw)\.?(?![A-Za-zÄÖÜäöüß])",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()

    prep = preposition.strip().lower() if preposition else None

    # Split multi-word query (e.g. "warten auf" -> core "warten", prep "auf")
    words = WORD_TOKEN_RE.findall(cleaned)
    terms: List[str] = []
    if len(words) == 2 and not prep and words[1].lower() in {
        "an", "auf", "aus", "bei", "für", "gegen", "in", "mit", "nach", "über", "um", "unter", "von", "vor", "zu"
    }:
        terms.append(words[0])
        prep = words[1].lower()
    elif words:
        terms.append(" ".join(words))

    if extra_forms:
        for raw_form in extra_forms:
            if not raw_form:
                continue
            # e.g. "hat gegeben" -> "gegeben", "er gibt" -> "gibt", "du fährst" -> "fährst"
            form_tokens = WORD_TOKEN_RE.findall(str(raw_form))
            if not form_tokens:
                continue
            candidate = form_tokens[-1]
            if len(candidate) >= 3 and candidate.lower() not in {"hat", "ist", "sich", "man", "der", "die", "das"}:
                if candidate not in terms:
                    terms.append(candidate)

    return terms, prep


def _fts_quote(term: str) -> str:
    safe = term.replace('"', "").strip()
    return f'"{safe}"' if safe else ""


def search_tatoeba(
    query: str,
    *,
    max_level: str = "B1",
    limit: int = 12,
    uk_only: bool = False,
    extra_forms: Optional[Sequence[str]] = None,
    preposition: Optional[str] = None,
    user_vocab_lemmas: Optional[Set[str]] = None,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Search offline Tatoeba FTS5 index for popular, natural <= B1 German phrases."""
    target = db_path or TATOEBA_DB_PATH
    if not target.exists():
        return {"ready": False, "query": query, "results": [], "total_candidates": 0}

    terms, prep = _extract_search_terms(query, extra_forms=extra_forms, preposition=preposition)
    if not terms:
        return {"ready": True, "query": query, "results": [], "total_candidates": 0}

    or_clause = " OR ".join(_fts_quote(t) for t in terms if _fts_quote(t))
    fts_expr = f"({or_clause}) AND {_fts_quote(prep)}" if prep else or_clause

    max_rank = LEVEL_ORDER.get(max_level, 3)
    allowed_levels = [lvl for lvl, rank in LEVEL_ORDER.items() if rank <= max_rank]
    placeholders = ",".join("?" for _ in allowed_levels)

    base_sql = f"""
        SELECT d.id, d.text, d.word_count, d.popularity, d.has_uk, d.level_est, d.uk_text, d.en_text
        FROM deu_fts f
        JOIN deu_sentences d ON d.id = f.rowid
        WHERE deu_fts MATCH ?
          AND d.level_est IN ({{levels}})
          {"AND d.has_uk = 1" if uk_only else ""}
        ORDER BY d.popularity DESC
        LIMIT 240
    """
    sql = base_sql.format(levels=placeholders)
    stale_sql = base_sql.format(levels="'B2+'")

    def _query_candidates(conn, expr: str) -> list[sqlite3.Row]:
        rows = list(conn.execute(sql, [expr, *allowed_levels]).fetchall())
        # Runtime-переоцінка застарілих рядків B2+: якщо маркер прибрано з B2_PLUS_MARKERS
        # (напр. «allerdings»), перераховуємо рівень без модифікації read-only бази.
        if max_rank < LEVEL_ORDER["B2+"]:
            for stale in conn.execute(stale_sql, [expr]).fetchall():
                re_level = estimate_cefr_level(stale["text"], stale["word_count"], stale["popularity"])
                if LEVEL_ORDER.get(re_level, 4) <= max_rank:
                    item = dict(stale)
                    item["level_est"] = re_level
                    rows.append(item)
        return rows

    try:
        ro_uri = f"file:{quote(target.resolve().as_posix(), safe='/:')}?mode=ro"
        with closing(sqlite3.connect(ro_uri, uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            candidates = _query_candidates(conn, fts_expr)
            if not candidates and len(terms) == 1 and " " in terms[0]:
                # Фолбек для сталих фраз: шукаємо за найдовшим значущим словом
                # (напр. «zum Wahnsinn bringen» → «Wahnsinn», якщо точна форма відсутня).
                stop = {"aber", "auch", "denn", "doch", "eine", "einen", "einem", "einer", "nicht", "oder", "sein", "sich", "sind", "war", "zum", "zur"}
                content_words = [w for w in WORD_TOKEN_RE.findall(terms[0]) if len(w) >= 4 and w.lower() not in stop]
                if content_words:
                    fallback_term = max(content_words, key=len)
                    candidates = _query_candidates(conn, _fts_quote(fallback_term))
                    if candidates:
                        terms = [*terms, fallback_term]
    except sqlite3.Error as exc:
        return {"ready": True, "query": query, "results": [], "total_candidates": 0, "error": str(exc)}

    vocab_set = user_vocab_lemmas or set()
    query_lower_set = {w.lower() for t in terms for w in WORD_TOKEN_RE.findall(t)}

    scored: List[Tuple[float, Dict[str, Any]]] = []
    seen_norm: Set[str] = set()

    for row in candidates:
        text = row["text"]
        norm = re.sub(r"\s+", " ", text.lower()).strip(" .!?")
        if norm in seen_norm:
            continue
        seen_norm.add(norm)

        tokens = WORD_TOKEN_RE.findall(text)
        lower_tokens = [t.lower() for t in tokens]
        overlap = sorted({t for t in lower_tokens if t in vocab_set and t not in query_lower_set and len(t) >= 4})

        # Frequency-first ranking: популярність німецької фрази є головним сигналом,
        # наявність перекладу — лише мікро-тайбрейкер (відсутній UK автоперекладається при активації).
        pop = int(row["popularity"])
        score = math.log1p(pop) * 3.2
        if row["has_uk"]:
            score += 0.35
        elif row["en_text"]:
            score += 0.15

        # Sweet spot length for everyday spoken German: 5..11 words
        wc = int(row["word_count"])
        if 5 <= wc <= 11:
            score += 1.4
        elif wc < 4:
            score -= 0.7

        # Cross-pollination bonus: sentence contains other words from user's dictionary
        score += min(len(overlap), 3) * 0.9

        # Gentle penalty for repetitive Tatoeba "Tom / Maria" template sentences
        if PLACEHOLDER_NAMES_RE.search(text):
            score -= 3.2

        # Penalty for outdated pre-1996 German spelling (daß, muß, wußte...)
        if OLD_SPELLING_RE.search(text):
            score -= 2.5

        scored.append(
            (
                score,
                {
                    "id": row["id"],
                    "de": text,
                    "uk": row["uk_text"],
                    "en": row["en_text"],
                    "popularity": pop,
                    "level": row["level_est"],
                    "level_is_estimated": True,
                    "word_count": wc,
                    "overlap_words": overlap[:5],
                    "score": round(score, 2),
                },
            )
        )

    scored.sort(key=lambda item: item[0], reverse=True)
    results = [item[1] for item in scored[: max(1, min(limit, 50))]]

    return {
        "ready": True,
        "query": query,
        "matched_terms": terms,
        "preposition": prep,
        "max_level": max_level,
        "total_candidates": len(candidates),
        "results": results,
    }
