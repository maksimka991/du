import array
import io
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend.app import app
from backend.tts_service import (
    _SPACED_SAMPLE_RATE,
    _segment_pcm_by_boundaries,
    build_spaced_audio,
    make_articulated_text,
)


class SpacedAudioTests(unittest.TestCase):
    def test_make_articulated_text_inserts_commas_cleanly(self):
        self.assertEqual(make_articulated_text("Schlüssel"), "Schlüssel")
        self.assertEqual(
            make_articulated_text("Wo ist mein Schlüssel?"),
            "Wo, ist, mein, Schlüssel?",
        )
        self.assertEqual(
            make_articulated_text("Ich habe Zeit, weil es ruhig ist."),
            "Ich, habe, Zeit, weil, es, ruhig, ist.",
        )

    def test_segment_and_build_spaced_wav_exact_duration(self):
        sr = _SPACED_SAMPLE_RATE
        # 3 synthetic "words" (200ms loud tone) separated by 180ms silence valleys
        tone = array.array("h", [8000] * int(sr * 0.20))
        valley = array.array("h", [0] * int(sr * 0.18))
        samples = array.array("h")
        samples.extend(tone)
        samples.extend(valley)
        samples.extend(tone)
        samples.extend(valley)
        samples.extend(tone)

        boundaries = [
            {"text": "Wo", "start_ms": 0.0, "end_ms": 200.0},
            {"text": "ist", "start_ms": 380.0, "end_ms": 580.0},
            {"text": "er", "start_ms": 760.0, "end_ms": 960.0},
        ]
        segs = _segment_pcm_by_boundaries(samples, boundaries, sr)
        self.assertEqual(len(segs), 3)

        with tempfile.TemporaryDirectory() as td:
            fake_mp3 = Path(td) / "demo.mp3"
            fake_mp3.write_bytes(b"fake")
            with patch("backend.tts_service._get_or_decode_segments", return_value=segs):
                wav_100, mime_100 = build_spaced_audio(fake_mp3, boundaries, 100)
                wav_400, mime_400 = build_spaced_audio(fake_mp3, boundaries, 400)

        self.assertEqual(mime_100, "audio/wav")
        self.assertEqual(mime_400, "audio/wav")
        with wave.open(io.BytesIO(wav_100), "rb") as w1, wave.open(io.BytesIO(wav_400), "rb") as w2:
            self.assertEqual(w1.getframerate(), sr)
            dur_100_ms = w1.getnframes() * 1000.0 / sr
            dur_400_ms = w2.getnframes() * 1000.0 / sr
            # 2 inter-word gaps * (400 - 100) ms = +600 ms
            self.assertAlmostEqual(dur_400_ms - dur_100_ms, 600.0, delta=2.0)

    def test_api_audio_spaced_endpoint_and_validation(self):
        client = TestClient(app)
        # Reject out-of-range gap_ms
        bad = client.get("/api/audio-spaced", params={"text": "Wo ist mein Schlüssel?", "gap_ms": 5000})
        self.assertEqual(bad.status_code, 422)

        with tempfile.TemporaryDirectory() as td:
            fake_mp3 = Path(td) / "art.mp3"
            fake_mp3.write_bytes(b"ID3fake")
            with (
                patch(
                    "backend.app.synthesize_articulated",
                    new=AsyncMock(return_value=(fake_mp3, [{"text": "Wo", "start_ms": 0, "end_ms": 100}])),
                ),
                patch(
                    "backend.app.build_spaced_audio",
                    return_value=(b"RIFFfakewav", "audio/wav"),
                ),
            ):
                res = client.get(
                    "/api/audio-spaced",
                    params={"text": "Wo ist mein Schlüssel?", "gap_ms": 350, "slow": "false"},
                )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers.get("content-type"), "audio/wav")
        self.assertEqual(res.content, b"RIFFfakewav")


if __name__ == "__main__":
    unittest.main()
