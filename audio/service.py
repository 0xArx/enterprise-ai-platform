"""Offline, single-user English speech adapter. No browser or network backend."""
import argparse
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import wave
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

RATE = 16000
MAX_SECONDS = 30
MAX_WAV = RATE * MAX_SECONDS * 2 + 4096
DEFAULT_MODEL = Path.home() / ".cache/whisper/base.en.pt"
TOKEN_FILE = Path(__file__).resolve().parent / ".local/token"


def setup_token(path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.exists():
        with path.open("x", encoding="ascii") as out:
            out.write(secrets.token_hex(32))
    if path.is_symlink() or path.stat().st_mode & 0o077:
        raise ValueError("Use a private token file with mode 0600")
    token = path.read_bytes().strip()
    if not re.fullmatch(rb"[a-f0-9]{64}", token):
        raise ValueError("Invalid speech token")
    return token


def pcm(data):
    """Keep client data away from subprocesses. Accept only short mono PCM."""
    try:
        with wave.open(io.BytesIO(data), "rb") as stream:
            count = stream.getnframes()
            if (stream.getnchannels() != 1 or stream.getsampwidth() != 2
                    or stream.getframerate() != RATE or stream.getcomptype() != "NONE"
                    or not 0 < count <= MAX_SECONDS * RATE):
                raise ValueError
            frames = stream.readframes(count)
            if len(frames) != 2 * count:
                raise ValueError
            return frames
    except (EOFError, wave.Error, OSError) as exc:
        raise ValueError("Malformed WAV") from exc


def speech(text):
    if (not isinstance(text, str) or not 1 <= len(text.strip()) <= 500 or "[[" in text
            or any(ord(c) < 32 for c in text)):
        raise ValueError("Expected plain text")
    with tempfile.TemporaryDirectory(prefix="local-speech-") as tmp:
        source = Path(tmp) / ("speech.aiff" if sys.platform == "darwin" else "speech.wav")
        target = Path(tmp) / "normalized.wav"
        if sys.platform == "darwin":
            command = ["say", "-v", "Samantha", "-o", str(source)]
        else:
            command = ["espeak-ng", "-v", "en-us", "--stdin", "-w", str(source)]
        subprocess.run(command, input=text.encode(), timeout=20, capture_output=True, check=True)
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(source),
                        "-ac", "1", "-ar", str(RATE), "-c:a", "pcm_s16le", str(target)],
                       check=True, capture_output=True, timeout=20)
        return target.read_bytes()


class Transcriber:
    def __init__(self, path):
        if not path.is_file():
            raise FileNotFoundError("Install the local Whisper checkpoint before startup")
        import torch
        import whisper
        torch.set_num_threads(2)
        # Pass an existing absolute file path so Whisper never fetches a named model.
        self.model = whisper.load_model(str(path.resolve()), device="cpu")

    def __call__(self, audio):
        import numpy as np
        samples = np.frombuffer(pcm(audio), dtype="<i2").astype(np.float32) / 32768
        return self.model.transcribe(samples, language="en", fp16=False, temperature=0,
                                     condition_on_previous_text=False, verbose=None)["text"].strip()


class Handler(BaseHTTPRequestHandler):
    timeout = 8

    def log_message(self, *args):
        # Keep text, URLs, tokens and transcriptions out of access logs.
        pass

    def reply(self, status, data=None, media="application/json"):
        if not isinstance(data, bytes):
            data = json.dumps(data or {"error": self.responses[status][0]}).encode()
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", media)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/readyz":
            return self.reply(200, {"status": "ready"})
        self.reply(404)

    def do_POST(self):
        if self.headers.get("Origin") or self.headers.get("Transfer-Encoding"):
            return self.reply(403)
        auth = self.headers.get("Authorization", "").encode()
        if not secrets.compare_digest(auth, b"Bearer " + self.server.key):
            return self.reply(401)
        routes = {"/speak": ("application/json", 4096), "/transcribe": ("audio/wav", MAX_WAV)}
        if self.path not in routes:
            return self.reply(404)
        media, limit = routes[self.path]
        if self.headers.get_content_type() != media:
            return self.reply(415)
        length = self.headers.get("Content-Length", "")
        if not re.fullmatch("[0-9]{1,9}", length):
            return self.reply(411)
        if not 0 < int(length) <= limit:
            return self.reply(413)
        try:
            body = self.rfile.read(int(length))
            if len(body) != int(length):
                raise ValueError
            if self.path == "/speak":
                obj = json.loads(body.decode("utf-8"))
                if not isinstance(obj, dict) or set(obj) != {"text"}:
                    raise ValueError
                return self.reply(200, speech(obj["text"]), "audio/wav")
            self.reply(200, {"text": self.server.transcribe(body)})
        except (ValueError, RecursionError):
            self.reply(400)
        except (OSError, RuntimeError, subprocess.SubprocessError):
            self.reply(503)


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    cli.add_argument("--port", type=int, default=18765)
    opts = cli.parse_args()
    os.umask(0o077)
    for binary in ("ffmpeg", "say" if sys.platform == "darwin" else "espeak-ng"):
        if not shutil.which(binary):
            raise SystemExit(f"Missing {binary}")
    key = setup_token(TOKEN_FILE)
    transcribe = Transcriber(opts.model)
    with HTTPServer(("127.0.0.1", opts.port), Handler) as server:
        server.key, server.transcribe = key, transcribe
        print(f"Speech service ready on 127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
