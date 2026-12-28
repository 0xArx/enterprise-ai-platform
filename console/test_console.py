"""Exercise the loopback request boundary without bringing up the model stack."""
import http.client
import json
import sys
import threading
import unittest
from pathlib import Path
from http.server import ThreadingHTTPServer

sys.path.insert(0, str(Path(__file__).resolve().parent))
import serve


class ConsoleTests(unittest.TestCase):
    def setUp(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), serve.Console)
        self.port = server.server_port
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def call(self, path, method="GET", **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            c.request(method, path, b"{}" if method == "POST" else None, headers)
            response = c.getresponse()
            return response.status, response.read()
        finally:
            c.close()

    def test_private_files_never_serve(self):
        for path in ("/.env", "/../audio/.local/token", "/serve.py", "/api/runbook"):
            self.assertEqual(self.call(path)[0], 404)
        self.assertEqual(self.call("/", Host="invalid.example")[0], 404)

    def test_origin_and_header(self):
        headers = {"X-Local-Console": "1"}
        self.assertEqual(self.call("/api/runbook", "POST")[0], 403)
        self.assertEqual(self.call("/api/runbook", "POST", Origin="https://example.org", **headers)[0], 403)
        status, raw = self.call("/api/runbook", "POST", **headers)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["text"], serve.RUNBOOK.read_text())

    def test_static_allowlist(self):
        for path in serve.FILES:
            status, raw = self.call(path)
            self.assertEqual(status, 200)
            self.assertTrue(raw)
            self.assertNotIn(b"API_TOKEN", raw)
