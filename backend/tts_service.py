import array
import asyncio
from collections import OrderedDict
import hashlib
import io
import json
import math
import re
import shutil
import subprocess
import wave
from contextlib import closing
from datetime import datetime
from pathlib import Path
from uuid import uuid4
import edge_tts

from backend.database import get_connection
from backend.storage import DATA_DIR, prepare_storage
from backend.vocab_parser import clean_spoken_lemma

AUDIO_DIR = DATA_DIR / "audio"

VOICE_DE_MALE = "de-DE-ConradNeural"
VOICE_DE_FEMALE = "de-DE-KatjaNeural"
VOICE_UK = "uk-UA-OstapNeural"

_SPACED_SAMPLE_RATE = 24000
_SPACED_SEGMENTS_CACHE: OrderedDict[tuple[str, int], list[array.array]] = OrderedDict()
_SPACED_CACHE_MAX = 64


def make_articulated_text(text: str) -> str:
    """
    Вставляє коми між словами німецького речення, щоб Edge Neural TTS
    вимовляв кожне слово чітко й відокремлено (з тихою паузою між словами),
    зберігаючи при цьому природну інтонацію речення (зокрема питання `?`).
    """
    tokens = text.strip().split()
    if len(tokens) <= 1:
        return text.strip()
    out: list[str] = []
    for idx, tok in enumerate(tokens):
        if idx < len(tokens) - 1 and not re.search(r"[,.;:!?…—–-]$", tok):
            out.append(tok + ",")
        else:
            out.append(tok)
    return " ".join(out)


def _get_articulated_dir() -> Path:
    d = AUDIO_DIR / "articulated"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_articulated_paths(text: str, voice: str, rate: str) -> tuple[Path, Path]:
    key = f"art|{voice}|{rate}|{text.strip()}"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]
    art_dir = _get_articulated_dir()
    return art_dir / f"{digest}.mp3", art_dir / f"{digest}.words.json"


async def synthesize_articulated(
    text: str,
    voice: str = VOICE_DE_MALE,
    rate: str = "+0%",
    *,
    force: bool = False,
) -> tuple[Path, list[dict]]:
    """
    Синтезує чітко артикульований MP3 через Edge Neural TTS із WordBoundary-мітками
    та кешує пару (.mp3 + .words.json) у AUDIO_DIR/articulated/.
    """
    prepare_storage()
    clean_text = text.strip()
    mp3_path, meta_path = get_articulated_paths(clean_text, voice, rate)

    if not force and mp3_path.exists() and mp3_path.stat().st_size > 200 and meta_path.exists():
        try:
            boundaries = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(boundaries, list):
                return mp3_path, boundaries
        except Exception:
            pass

    art_text = make_articulated_text(clean_text)
    communicate = edge_tts.Communicate(
        text=art_text,
        voice=voice,
        rate=rate,
        boundary="WordBoundary",
    )
    mp3_bytes = bytearray()
    boundaries: list[dict] = []
    async for chunk in communicate.stream():
        ctype = chunk.get("type")
        if ctype == "audio":
            mp3_bytes.extend(chunk["data"])
        elif ctype == "WordBoundary":
            boundaries.append(
                {
                    "text": chunk.get("text", ""),
                    "start_ms": round(chunk["offset"] / 10000.0, 2),
                    "end_ms": round((chunk["offset"] + chunk["duration"]) / 10000.0, 2),
                }
            )

    if len(mp3_bytes) <= 200:
        raise ValueError("Отримано неповний артикульований MP3")

    art_dir = _get_articulated_dir()
    tmp_mp3 = art_dir / f".{uuid4().hex}.part"
    tmp_meta = art_dir / f".{uuid4().hex}.json"
    try:
        tmp_mp3.write_bytes(bytes(mp3_bytes))
        tmp_meta.write_text(json.dumps(boundaries, ensure_ascii=False), encoding="utf-8")
        tmp_mp3.replace(mp3_path)
        tmp_meta.replace(meta_path)
    finally:
        tmp_mp3.unlink(missing_ok=True)
        tmp_meta.unlink(missing_ok=True)

    return mp3_path, boundaries


def _rms_window(samples: array.array, center_ms: float, sample_rate: int = _SPACED_SAMPLE_RATE) -> float:
    half = int(sample_rate * 0.005)  # 5ms half-window -> 10ms total
    center = int(center_ms * sample_rate / 1000.0)
    lo = max(0, center - half)
    hi = min(len(samples), center + half)
    if hi <= lo:
        return 0.0
    total = 0.0
    for s in samples[lo:hi]:
        total += s * s
    return math.sqrt(total / (hi - lo))


def _apply_edge_fades(seg: array.array, fade_ms: float = 6.0, sample_rate: int = _SPACED_SAMPLE_RATE) -> array.array:
    out = array.array("h", seg)
    n = len(out)
    fade_n = min(int(sample_rate * fade_ms / 1000.0), n // 3)
    if fade_n <= 1:
        return out
    for i in range(fade_n):
        factor = i / fade_n
        out[i] = int(out[i] * factor)
        out[n - 1 - i] = int(out[n - 1 - i] * factor)
    return out


def _segment_pcm_by_boundaries(
    samples: array.array,
    boundaries: list[dict],
    sample_rate: int = _SPACED_SAMPLE_RATE,
) -> list[array.array]:
    """
    Розрізає 16-bit PCM по тихих долинах між словами (з урахуванням ~50ms MP3-зсуву),
    зберігаючи 20ms природного хвоста/початку кожного слова та плавний 6ms fade.
    """
    if len(boundaries) <= 1 or not samples:
        return [samples]

    total_ms = len(samples) * 1000.0 / sample_rate
    cut_ranges: list[tuple[int, int]] = []
    ms_to_idx = lambda ms: max(0, min(len(samples), int(ms * sample_rate / 1000.0)))

    for i in range(len(boundaries) - 1):
        end_ms = float(boundaries[i]["end_ms"])
        nxt_ms = float(boundaries[i + 1]["start_ms"])
        scan_lo = max(0.0, end_ms)
        scan_hi = min(total_ms - 5.0, nxt_ms + 90.0)
        if scan_hi <= scan_lo:
            mid = ms_to_idx((end_ms + nxt_ms) / 2.0)
            cut_ranges.append((mid, mid))
            continue

        quiet_pts: list[float] = []
        best_ms = (scan_lo + scan_hi) / 2.0
        best_rms = float("inf")
        t = scan_lo
        while t <= scan_hi:
            r = _rms_window(samples, t, sample_rate)
            if r < best_rms:
                best_rms = r
                best_ms = t
            if r < 260.0:
                quiet_pts.append(t)
            t += 5.0

        if len(quiet_pts) >= 2:
            q_start = quiet_pts[0]
            q_end = quiet_pts[-1]
            # Залишаємо 20ms запасу з обох боків для м'яких приголосних
            left_ms = min(q_start + 20.0, (q_start + q_end) / 2.0)
            right_ms = max(q_end - 20.0, left_ms)
        else:
            left_ms = best_ms
            right_ms = best_ms
        cut_ranges.append((ms_to_idx(left_ms), ms_to_idx(right_ms)))

    segments: list[array.array] = []
    start_idx = 0
    for cut_end, next_start in cut_ranges:
        end_idx = max(start_idx, cut_end)
        segments.append(_apply_edge_fades(samples[start_idx:end_idx], 6.0, sample_rate))
        start_idx = max(end_idx, next_start)
    segments.append(_apply_edge_fades(samples[start_idx:], 6.0, sample_rate))
    return segments


def _get_or_decode_segments(mp3_path: Path, boundaries: list[dict]) -> list[array.array] | None:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return None
    cache_key = (str(mp3_path), mp3_path.stat().st_mtime_ns)
    cached = _SPACED_SEGMENTS_CACHE.get(cache_key)
    if cached is not None:
        _SPACED_SEGMENTS_CACHE.move_to_end(cache_key)
        return cached

    proc = subprocess.run(
        [
            ffmpeg_bin,
            "-v",
            "error",
            "-i",
            str(mp3_path),
            "-f",
            "s16le",
            "-ac",
            "1",
            "-ar",
            str(_SPACED_SAMPLE_RATE),
            "pipe:1",
        ],
        capture_output=True,
        check=True,
    )
    samples = array.array("h")
    samples.frombytes(proc.stdout)
    segments = _segment_pcm_by_boundaries(samples, boundaries, _SPACED_SAMPLE_RATE)
    _SPACED_SEGMENTS_CACHE[cache_key] = segments
    while len(_SPACED_SEGMENTS_CACHE) > _SPACED_CACHE_MAX:
        _SPACED_SEGMENTS_CACHE.popitem(last=False)
    return segments


def build_spaced_audio(
    mp3_path: Path,
    boundaries: list[dict],
    gap_ms: int,
) -> tuple[bytes, str]:
    """
    Повертає (audio_bytes, media_type) з точною паузою `gap_ms` мс між кожним словом.
    Якщо ffmpeg доступний — збирає точний 24kHz WAV; інакше повертає артикульований MP3.
    """
    clamped_gap = max(0, min(2000, int(gap_ms)))
    segments = _get_or_decode_segments(mp3_path, boundaries)
    if not segments:
        return mp3_path.read_bytes(), "audio/mpeg"

    silence_samples = int(_SPACED_SAMPLE_RATE * clamped_gap / 1000.0)
    silence = array.array("h", [0]) * silence_samples
    combined = array.array("h")
    for idx, seg in enumerate(segments):
        if idx > 0 and silence_samples > 0:
            combined.extend(silence)
        combined.extend(seg)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(_SPACED_SAMPLE_RATE)
        wf.writeframes(combined.tobytes())
    return buf.getvalue(), "audio/wav"


def resolve_voice_for_audio_url(url: str | None) -> str:
    """Повертає голос (Conrad / Katja), який використовувався для оригінального MP3."""
    if not url:
        return VOICE_DE_MALE
    try:
        with closing(get_connection()) as conn:
            row = conn.execute(
                "SELECT voice FROM audio_cache WHERE url = ? LIMIT 1",
                (url.strip(),),
            ).fetchone()
            if row and row["voice"] and str(row["voice"]).startswith("de-"):
                return str(row["voice"])
    except Exception:
        pass
    return VOICE_DE_MALE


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
