import asyncio
import hashlib
from contextlib import closing
from datetime import datetime
from uuid import uuid4
import edge_tts

from backend.database import get_connection
from backend.storage import DATA_DIR, prepare_storage
from backend.vocab_parser import clean_spoken_lemma

AUDIO_DIR = DATA_DIR / "audio"

VOICE_DE_MALE = "de-DE-ConradNeural"
VOICE_DE_FEMALE = "de-DE-KatjaNeural"
VOICE_UK = "uk-UA-OstapNeural"


def get_audio_filename(text: str, voice: str, rate: str) -> str:
    key = f"{voice}|{rate}|{text.strip()}"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]
    return f"{digest}.mp3"


async def synthesize_text(
    text: str,
    voice: str = VOICE_DE_MALE,
    rate: str = "+0%",
    *,
    force: bool = False,
    clean_lemma: bool = False,
) -> str:
    prepare_storage()
    clean_text = clean_spoken_lemma(text) if clean_lemma else text.strip()
    if not clean_text:
        clean_text = text.strip()
    filename = get_audio_filename(clean_text, voice, rate)
    filepath = AUDIO_DIR / filename
    url = f"/audio/{filename}"

    if not force and filepath.exists() and filepath.stat().st_size > 200:
        try:
            lang = "uk" if voice.startswith("uk-") else "de"
            now = datetime.now().isoformat(timespec="seconds")
            with closing(get_connection()) as conn, conn:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO audio_cache (cache_key, text, lang, voice, rate, url, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (filename[:-4], clean_text, lang, voice, rate, url, now),
                )
        except Exception:
            pass
        return url

    temporary = AUDIO_DIR / f".{uuid4().hex}.part"
    try:
        communicate = edge_tts.Communicate(text=clean_text, voice=voice, rate=rate)
        await communicate.save(str(temporary))
        if temporary.stat().st_size <= 200:
            raise ValueError("Отримано неповний MP3")
        temporary.replace(filepath)
    finally:
        temporary.unlink(missing_ok=True)

    try:
        now = datetime.now().isoformat(timespec="seconds")
        lang = "uk" if voice.startswith("uk-") else "de"
        with closing(get_connection()) as conn, conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO audio_cache (cache_key, text, lang, voice, rate, url, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (filename[:-4], clean_text, lang, voice, rate, url, now),
            )
    except Exception:
        pass
    return url


async def generate_missing_audio_all(force: bool = False, *, sentence_ids: list[int] | None = None) -> dict:
    targets = None if sentence_ids is None else set(sentence_ids)
    stats = {"generated": 0, "failed": 0, "total_checked": 0, "failed_sentence_ids": []}
    if targets == set():
        return stats
    with closing(get_connection()) as conn:
        rows = conn.execute("SELECT * FROM sentences ORDER BY id").fetchall()

    semaphore = asyncio.Semaphore(4)

    async def process_sentence(row) -> tuple[int, bool, list[tuple[str, str, str]]]:
        sentence_id = row["id"]
        voice = VOICE_DE_MALE if sentence_id % 2 else VOICE_DE_FEMALE
        tracks = [
            ("audio_de_normal", "de", voice, "+0%"),
            ("audio_de_slow", "de", voice, "-22%"),
            ("audio_uk", "uk", VOICE_UK, "+5%"),
        ]
        pending = [
            track for track in tracks if force or not row[track[0]]
            or not (AUDIO_DIR / row[track[0]].rsplit("/", 1)[-1]).is_file()
        ]
        if not pending:
            return sentence_id, None, []

        updates: list[tuple[str, str, str]] = []
        failed = False
        async with semaphore:
            for field, language, v_name, rate in pending:
                try:
                    url = await synthesize_text(row[language], v_name, rate, force=force)
                    updates.append((field, language, url))
                except Exception as error:
                    print(f"[TTS Warning] Failed for sentence {sentence_id}: {error}")
                    failed = True
        return sentence_id, failed, updates

    candidates = [r for r in rows if targets is None or r["id"] in targets]
    results = await asyncio.gather(*(process_sentence(r) for r in candidates))

    row_by_id = {r["id"]: r for r in candidates}
    with closing(get_connection()) as conn, conn:
        for sentence_id, failed, updates in results:
            if failed is None:
                continue
            stats["total_checked"] += 1
            orig = row_by_id[sentence_id]
            for field, language, url in updates:
                conn.execute(
                    f"UPDATE sentences SET {field} = ? WHERE id = ? AND {language} = ?",
                    (url, sentence_id, orig[language]),
                )
            if failed:
                stats["failed_sentence_ids"].append(sentence_id)
                stats["failed"] += 1
            else:
                stats["generated"] += 1

    return stats


def cleanup_orphan_audio_files() -> dict:
    """
    Видаляє MP3-файли, які більше не прив'язані до жодного речення у sentences,
    а також чистить відповідні застарілі рядки у таблиці audio_cache.
    """
    prepare_storage()
    referenced: set[str] = set()
    with closing(get_connection()) as conn, conn:
        for row in conn.execute("SELECT audio_de_normal, audio_de_slow, audio_uk FROM sentences").fetchall():
            for col in ("audio_de_normal", "audio_de_slow", "audio_uk"):
                val = row[col] or ""
                if val:
                    referenced.add(val.rsplit("/", 1)[-1])
        # Чистимо застарілі рядки audio_cache, на які не посилається жодне речення
        cache_rows = conn.execute("SELECT cache_key, url FROM audio_cache").fetchall()
        stale_keys = [
            (r["cache_key"],)
            for r in cache_rows
            if (r["url"] or "").rsplit("/", 1)[-1] not in referenced
        ]
        if stale_keys:
            conn.executemany("DELETE FROM audio_cache WHERE cache_key = ?", stale_keys)

    removed = 0
    freed_bytes = 0
    if AUDIO_DIR.exists():
        for mp3 in AUDIO_DIR.glob("*.mp3"):
            if mp3.name not in referenced:
                try:
                    freed_bytes += mp3.stat().st_size
                    mp3.unlink()
                    removed += 1
                except OSError:
                    pass
    return {"removed_files": removed, "removed_cache_rows": len(stale_keys), "freed_kb": round(freed_bytes / 1024, 1)}
