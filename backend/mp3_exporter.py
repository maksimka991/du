import random
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from backend import tts_service
from backend.database import get_all_cards

# Валідний 24 мс кадр тиші у форматі Edge-TTS (MPEG-2 Layer III, 48 kbps, 24000 Hz, Mono, 144 байти)
SILENT_MP3_FRAME_24MS = bytes.fromhex("fff364c4000000034800000000") + (b"\x55" * 131)


def silence_bytes(seconds: float) -> bytes:
    frames = max(1, round((seconds * 1000.0) / 24.0))
    return SILENT_MP3_FRAME_24MS * frames


def _convert_wav_to_mp3_bytes(filepath: Path) -> bytes:
    """Конвертує локальний WAV (напр. Piper Eva K) у сумісний 24kHz/48kbps Mono MP3."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return b""
    try:
        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-v",
                "error",
                "-i",
                str(filepath),
                "-ar",
                "24000",
                "-ac",
                "1",
                "-b:a",
                "48k",
                "-f",
                "mp3",
                "pipe:1",
            ],
            capture_output=True,
            check=True,
            timeout=15,
        )
        return proc.stdout if len(proc.stdout) > 100 else b""
    except Exception:
        return b""


def _read_track(audio_url: str) -> bytes:
    if not audio_url:
        return b""
    filename = audio_url.rsplit("/", 1)[-1]
    filepath: Path = tts_service.AUDIO_DIR / filename
    if not filepath.is_file():
        return b""
    raw = filepath.read_bytes()
    if not raw:
        return b""
    # Захист від сирого склеювання WAV (Piper) з MP3-кадрами тиші
    if filepath.suffix.lower() == ".wav" or raw.startswith(b"RIFF"):
        return _convert_wav_to_mp3_bytes(filepath)
    return raw


def build_mp3_lesson(
    pattern: str = "random_word_3",
    category: Optional[str] = None,
    pause_sec: float = 1.8,
) -> bytes:
    """
    Склеює закешовані MP3-файли речень і точні паузи тиші в один готовий MP3-урок
    для офлайн-прослуховування на телефоні чи в дорозі.
    """
    cards = get_all_cards(category=category if category and category != "all" else None)
    if pattern == "random_word_3":
        cards = list(cards)
        random.shuffle(cards)

    chunks: list[bytes] = []
    short_pause = silence_bytes(max(0.6, min(pause_sec, 6.0)))
    word_pause = silence_bytes(max(1.0, min(pause_sec + 0.8, 7.0)))
    recall_pause = silence_bytes(max(2.0, min(pause_sec + 1.2, 8.0)))

    for card in cards:
        sentences = card.get("sentences") or []
        for idx, sent in enumerate(sentences):
            de_norm = _read_track(sent.get("audio_de_normal", ""))
            de_slow = _read_track(sent.get("audio_de_slow", ""))
            uk_track = _read_track(sent.get("audio_uk", ""))

            if pattern == "recall":
                if uk_track:
                    chunks.append(uk_track)
                    chunks.append(recall_pause)
                if de_slow:
                    chunks.append(de_slow)
                    chunks.append(silence_bytes(0.9))
                if de_norm:
                    chunks.append(de_norm)
                    chunks.append(short_pause)
            elif pattern == "immersion":
                if de_norm:
                    chunks.append(de_norm)
                    chunks.append(silence_bytes(0.8))
                if uk_track:
                    chunks.append(uk_track)
                    chunks.append(silence_bytes(0.8))
                if de_norm:
                    chunks.append(de_norm)
                    chunks.append(short_pause)
            elif pattern == "de_only":
                if de_slow:
                    chunks.append(de_slow)
                    chunks.append(silence_bytes(0.9))
                if de_norm:
                    chunks.append(de_norm)
                    chunks.append(short_pause if idx + 1 < len(sentences) else word_pause)
            else:
                # random_word_3 або de_fast (тільки природна швидкість 1.0x)
                if de_norm:
                    chunks.append(de_norm)
                    chunks.append(short_pause if idx + 1 < len(sentences) else word_pause)

    return b"".join(chunks)
