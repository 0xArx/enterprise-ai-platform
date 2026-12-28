"""No real voice, model, network service or persisted key needed for these tests."""
import http.client
import io
import json
import os
import secrets
import sys
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import demo
import service


def wav(seconds=1, rate=16000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as stream:
        stream.setparams((1, 2, rate, 0, "NONE", ""))
        stream.writeframes(b"\x00\x00" * rate * seconds)
    return buf.getvalue()


class SpeechTests(unittest.TestCase):
    def test_word_edits(self):
        self.assertEqual(demo.score("The team, here.", "THE team here!"), (0, 3))
        self.assertEqual(demo.score("two green doors", "blue doors"), (2, 3))
        self.assertEqual(demo.score("door", "the red door"), (2, 1))
        with self.assertRaises(ValueError):
            demo.score("?!", "hello")

    def test_only_short_pcm(self):
        self.assertEqual(len(service.pcm(wav())), 32000)
        for bad in (b"empty", wav(0), wav(rate=8000), wav(seconds=31), wav()[:-8]):
            with self.assertRaises(ValueError):
                service.pcm(bad)

    def test_invalid_speech(self):
        for bad in (None, " ", "x" * 501, "[[rate 0]]", "x\n"):
            with self.assertRaises(ValueError):
                service.speech(bad)

    def test_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "token"
            mode = os.umask(0o077)
            try:
                token = service.setup_token(path)
                self.assertEqual(service.setup_token(path), token)
                path.chmod(0o644)
                with self.assertRaises(ValueError):
                    service.setup_token(path)
            finally:
                os.umask(mode)

    def test_offline_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(FileNotFoundError):
            service.Transcriber(Path(tmp) / "absent.pt")

    def test_http_boundary(self):
        with service.HTTPServer(("127.0.0.1", 0), service.Handler) as srv:
            srv.key = secrets.token_hex(32).encode()
            srv.transcribe = lambda audio: str(len(service.pcm(audio)))
            thread = threading.Thread(target=srv.serve_forever, daemon=True)
            thread.start()
            try:
                port = srv.server_port
                key = srv.key.decode()
                with self.assertRaisesRegex(RuntimeError, "401"):
                    demo.request(port, "", "/speak", {"text": "test"})
                with self.assertRaisesRegex(RuntimeError, "400"):
                    demo.request(port, key, "/transcribe", b"not a wav")
                with patch.object(service, "speech", return_value=wav()):
                    audio = demo.request(port, key, "/speak", {"text": "local"})
                self.assertEqual(demo.request(port, key, "/transcribe", audio)["text"], "32000")
                conn = http.client.HTTPConnection("127.0.0.1", port)
                conn.request("POST", "/speak", b"{}", headers={"Origin": "http://example.org"})
                self.assertEqual(conn.getresponse().status, 403)
                conn.close()
            finally:
                srv.shutdown()
                thread.join()
