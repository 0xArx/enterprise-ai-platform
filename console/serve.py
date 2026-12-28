"""Same-origin, loopback-only operator console. No credentials go to the browser."""
import argparse
import http.client
import json
import math
import os
import re
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "scripts"))
from synthesize import generate

API = int(os.environ.get("API_PORT", "18080"))
AUDIO = int(os.environ.get("AUDIO_PORT", "18765"))
MODEL = os.environ.get("SYNTH_MODEL", "policy-writer")
OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:18434").rstrip("/")
SYNTH = threading.BoundedSemaphore(1)
FILES = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript"),
         "/style.css": ("style.css", "text/css"), "/favicon.svg": ("favicon.svg", "image/svg+xml")}
RUNBOOK = ROOT / "docs" / "operations.md"
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
       "media-src blob:; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")


class Unavailable(Exception):
    pass


def key(port):
    if port == AUDIO:
        return (ROOT / "audio/.local/token").read_text().strip()
    if os.environ.get("API_TOKEN"):
        return os.environ["API_TOKEN"]
    return dict(line.split("=", 1) for line in (ROOT / ".env").read_text().splitlines()
                if line.startswith("API_TOKEN="))["API_TOKEN"]


def fetch(port, path, data=None, *, auth=False, binary=False, timeout=80):
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        headers = {}
        if auth:
            headers["Authorization"] = "Bearer " + key(port)
        if data is not None:
            headers["Content-Type"] = "audio/wav" if binary else "application/json"
            if not binary:
                data = json.dumps(data).encode()
        client.request("GET" if data is None else "POST", path, data, headers)
        result = client.getresponse()
        if result.status in (400, 413, 415, 422):
            raise ValueError("Invalid request")
        if result.status >= 300:
            raise Unavailable
        payload = result.read()
        if path == "/metrics":
            return payload.decode()
        if path == "/speak":
            return payload
        return json.loads(payload)
    finally:
        client.close()


def health():
    state = {"api": False, "speech": False, "model": False, "modelName": MODEL}
    for port, path, name in [(API, "/livez", "live"), (API, "/readyz", "api"),
                             (AUDIO, "/readyz", "speech")]:
        try:
            data = fetch(port, path, timeout=2)
            state[name] = data.get("role") == "api" if port == API else data.get("status") == "ready"
        except (OSError, http.client.HTTPException, ValueError, Unavailable):
            state[name] = False
    try:
        metrics = fetch(API, "/metrics", timeout=2)
        names = {"queue": r"platform_queue_depth",
                 "requests": r'platform_request_seconds_count\{route="/ask",status="200"\}',
                 "tokens": r"platform_tokens_total"}
        for name, pattern in names.items():
            match = re.search("^" + pattern + r" ([\d.eE+-]+)$", metrics, re.M)
            if match and math.isfinite(float(match[1])):
                state[name] = int(float(match[1]))
    except (OSError, http.client.HTTPException, ValueError, Unavailable):
        pass
    try:
        found = re.fullmatch(r"http://(?:127\.0\.0\.1|localhost):(\d+)", OLLAMA)
        if found:
            tags = fetch(int(found.group(1)), "/api/tags", timeout=2)
            state["model"] = any(x["name"] in (MODEL, MODEL + ":latest") for x in tags["models"])
    except (OSError, http.client.HTTPException, KeyError, ValueError, Unavailable):
        pass
    return state


def synthesize(body):
    if not SYNTH.acquire(blocking=False):
        raise Unavailable
    try:
        with tempfile.TemporaryDirectory() as directory:
            title = re.sub(r"[^a-zA-Z0-9._-]", "_", body["title"]).strip(".") or "source.md"
            source = Path(directory) / title
            lines = body["text"].splitlines()
            source.write_text("\n".join(lines[:32]), encoding="utf-8")
            rows = []
            for row in generate(source, OLLAMA, MODEL):
                rows.append(row)
                if len(rows) == 5:
                    break
            return {"rows": rows}
    finally:
        SYNTH.release()


def process(path, body):
    if path == "/api/status":
        return health()
    if path == "/api/runbook":
        return {"title": RUNBOOK.name, "text": RUNBOOK.read_text(encoding="utf-8")}
    if path == "/api/ask":
        start = time.monotonic()
        answer = fetch(API, "/ask", {"question": body["question"]}, auth=True)
        answer["elapsed"] = round((time.monotonic() - start) * 1000)
        return answer
    if path in ("/api/index", "/api/generate"):
        if not (0 < len(body["title"].strip()) <= 120 and 0 < len(body["text"].strip()) <= 60000):
            raise ValueError
        if path == "/api/generate":
            return synthesize(body)
        item = fetch(API, "/documents", {"title": body["title"], "text": body["text"]}, auth=True)
        for _ in range(30):
            status = fetch(API, "/documents/" + item["id"], auth=True)
            if status["ready"]:
                return status
            time.sleep(1)
        return {"ready": False}
    if path == "/api/speak":
        return fetch(AUDIO, "/speak", {"text": body["text"]}, auth=True)
    if path == "/api/transcribe":
        return fetch(AUDIO, "/transcribe", body, auth=True, binary=True)
    raise ValueError


class Console(BaseHTTPRequestHandler):
    timeout = 12

    def log_message(self, *args):
        pass

    def reply(self, code, data, content="application/json"):
        if not isinstance(data, bytes):
            data = json.dumps(data, allow_nan=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", content)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def trusted(self):
        port = self.server.server_port
        host = self.headers.get("Host", "")
        return (host in (f"127.0.0.1:{port}", f"localhost:{port}") and
                self.headers.get("Sec-Fetch-Site") in (None, "none", "same-origin") and
                self.headers.get("Origin") in (None, "http://" + host))

    def do_GET(self):
        if not self.trusted() or self.path not in FILES:
            return self.reply(404, {})
        name, content = FILES[self.path]
        self.reply(200, (HERE / name).read_bytes(), content)

    def do_POST(self):
        if (not self.trusted() or self.headers.get("X-Local-Console") != "1"
                or self.headers.get("Transfer-Encoding")):
            return self.reply(403, {})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 970000:
                return self.reply(413, {})
            raw = self.rfile.read(length)
            data = raw if self.path == "/api/transcribe" else json.loads(raw.decode("utf-8"))
            result = process(self.path, data)
        except (KeyError, TypeError, AttributeError, ValueError, RecursionError):
            return self.reply(400, {"error": "Check the input and try again."})
        except (OSError, http.client.HTTPException, Unavailable):
            return self.reply(503, {"error": "Local service unavailable. Check the runtime panel."})
        self.reply(200, result, "audio/wav" if isinstance(result, bytes) else "application/json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", default=18110, type=int)
    with ThreadingHTTPServer(("127.0.0.1", parser.parse_args().port), Console) as server:
        print(f"Console ready at http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()
