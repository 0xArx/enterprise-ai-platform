"""Run inside the application image. Exercise the actual FastAPI instrumentation on loopback."""
import http.server
import os
import socket
import threading
import time
import urllib.error
import urllib.request

import uvicorn
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

seen = []


class Receiver(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        assert self.path == "/v1/traces"
        body = self.rfile.read(int(self.headers["Content-Length"]))
        message = ExportTraceServiceRequest.FromString(body)
        for resource in message.resource_spans:
            for scope in resource.scope_spans:
                seen.extend(span.name for span in scope.spans)
        self.send_response(200)
        self.send_header("Content-Type", "application/x-protobuf")
        self.end_headers()


with http.server.HTTPServer(("127.0.0.1", 0), Receiver) as collector, socket.socket() as sock:
    threading.Thread(target=collector.serve_forever, daemon=True).start()
    os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] = f"http://127.0.0.1:{collector.server_port}"
    from src.app import app, provider
    sock.bind(("127.0.0.1", 0))
    service = uvicorn.Server(uvicorn.Config(app, lifespan="off", access_log=False))
    thread = threading.Thread(target=service.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    for _ in range(100):
        if service.started:
            break
        time.sleep(0.05)
    with urllib.request.urlopen(f"http://127.0.0.1:{sock.getsockname()[1]}/metrics", timeout=5) as r:
        assert r.status == 200
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{sock.getsockname()[1]}/ask", data=b"{}", timeout=5)
    except urllib.error.HTTPError as e:
        assert e.code == 401
    service.should_exit = True
    thread.join(5)
    assert provider.force_flush(timeout_millis=8000)
    collector.shutdown()
    assert "POST /ask" in seen and not any("/metrics" in name for name in seen), seen
    print("Verified OTLP export and health endpoint exclusions", seen)
