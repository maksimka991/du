import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend import tts_service
from backend.app import app


class TTSVoicesTests(unittest.TestCase):
    def test_resolve_de_voice_and_filenames(self):
        self.assertEqual(tts_service.resolve_de_voice("auto"), tts_service.VOICE_DE_FEMALE)
        self.assertEqual(tts_service.resolve_de_voice("edge_tanja"), "de-DE-TanjaNeural")
        self.assertEqual(tts_service.resolve_de_voice("edge_christoph"), "de-DE-ChristophNeural")
        self.assertEqual(tts_service.resolve_de_voice("piper_eva"), "piper:de_DE-eva_k-x_low")

        self.assertTrue(tts_service.get_audio_filename("Hallo", "de-DE-TanjaNeural", "+0%").endswith(".mp3"))
        self.assertTrue(
            tts_service.get_audio_filename("Hallo", "piper:de_DE-eva_k-x_low", "+0%").endswith(".wav")
        )

    def test_api_tts_voice_presets_and_validation(self):
        client = TestClient(app)
        bad = client.post("/api/tts", json={"text": "Hallo", "lang": "de", "voice": "unknown_voice"})
        self.assertEqual(bad.status_code, 422)

        with patch("backend.app.synthesize_text", new=AsyncMock(return_value="/audio/abc.wav")) as mock_syn:
            res = client.post(
                "/api/tts",
                json={"text": "Wo ist mein Schlüssel?", "lang": "de", "slow": False, "voice": "piper_eva"},
            )
            self.assertEqual(res.status_code, 200)
            body = res.json()
            self.assertEqual(body["url"], "/audio/abc.wav")
            self.assertEqual(body["voice"], "piper:de_DE-eva_k-x_low")
            mock_syn.assert_awaited_once_with(
                "Wo ist mein Schlüssel?",
                voice="piper:de_DE-eva_k-x_low",
                rate="+0%",
                clean_lemma=False,
            )

    def test_edge_falls_back_to_local_piper_when_installed(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            audio_dir = root / "audio"
            piper_dir = root / "piper_models"
            audio_dir.mkdir()
            piper_dir.mkdir()
            (piper_dir / "de_DE-eva_k-x_low.onnx").write_bytes(b"mock-onnx")

            class FailingComm:
                def __init__(self, *args, **kwargs):
                    pass

                async def save(self, path):
                    raise OSError("Edge 403 blocked")

            fake_wav = b"RIFF" + b"\x00" * 300
            with (
                patch.object(tts_service, "AUDIO_DIR", audio_dir),
                patch.object(tts_service, "prepare_storage", lambda: None),
                patch.object(tts_service.edge_tts, "Communicate", FailingComm),
                patch.object(tts_service, "_synthesize_piper_wav_bytes", return_value=fake_wav),
            ):
                url = asyncio.run(tts_service.synthesize_text("Wo ist mein Schlüssel?", voice="de-DE-TanjaNeural"))
            self.assertTrue(url.endswith(".wav"))
            self.assertTrue((audio_dir / Path(url).name).is_file())

    def test_mp3_exporter_handles_piper_wav_tracks_safely(self):
        import io
        import wave
        from backend import mp3_exporter

        with tempfile.TemporaryDirectory() as td:
            audio_dir = Path(td)
            wav_path = audio_dir / "piper_sample.wav"
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(b"\x00\x00" * 3200)
            wav_path.write_bytes(buf.getvalue())

            with patch.object(tts_service, "AUDIO_DIR", audio_dir):
                # 1. Без ffmpeg WAV не повинен склеюватися сирими RIFF-байтами у битий MP3
                with patch("backend.mp3_exporter.shutil.which", return_value=None):
                    self.assertEqual(mp3_exporter._read_track("/audio/piper_sample.wav"), b"")

                # 2. З ffmpeg WAV конвертується у валідний MP3 (без RIFF-заголовка)
                if mp3_exporter.shutil.which("ffmpeg"):
                    converted = mp3_exporter._read_track("/audio/piper_sample.wav")
                    self.assertTrue(len(converted) > 100)
                    self.assertFalse(converted.startswith(b"RIFF"))


if __name__ == "__main__":
    unittest.main()
