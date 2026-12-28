"""Synthetic acceptance and load checks. Only the local lab by default."""
import concurrent.futures
import json
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

endpoint = os.getenv("BASE_URL", "http://127.0.0.1:18080")
token = os.getenv("API_TOKEN") or dict(line.split("=", 1) for line in
    Path(".env").read_text().splitlines() if "=" in line)["API_TOKEN"]
policy = {"title": "Warehouse returns", "text": Path("samples/returns.md").read_text()}
query = {"question": "When must warehouse supervisors inspect returned equipment?"}


def call(path, body=None, key=token):
    req = urllib.request.Request(endpoint + path, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
    with urllib.request.urlopen(req, timeout=65) as res:
        return json.load(res)


def ask(_):
    start = time.monotonic()
    data = call("/ask", query)
    assert "five business days" in data["sources"][0]["text"].lower(), data
    assert "five business days" in data["answer"].lower() or "5 business days" in data["answer"].lower()
    return (time.monotonic()-start) * 1000


def smoke():
    assert call("/readyz")["role"] == "api"
    try:
        call("/ask", query, "invalid")
    except urllib.error.HTTPError as response:
        assert response.code == 401
    else:
        raise AssertionError("Unauthenticated query succeeded")
    doc = call("/documents", policy)["id"]
    assert call("/documents", policy)["id"] == doc
    for _ in range(90):
        if call("/documents/" + doc)["ready"]:
            break
        time.sleep(1)
    else:
        raise TimeoutError("Index did not become ready")
    ask(None)
    assert not call("/ask", {"question": "Giraffe reproduction?"})["sources"]
    with urllib.request.urlopen(endpoint + "/metrics", timeout=6) as r:
        assert b"platform_queue_depth" in r.read()
    print("PASS readiness, authorization, duplicate ingest, indexing, citation, answer, abstention and metrics")
    print("Answer mode:", call("/ask", query)["mode"])


if __name__ == "__main__":
    smoke()
    if "--load" in sys.argv:
        count = int(os.getenv("REQUESTS", 100))
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            times = sorted(pool.map(ask, range(count)))
        print(f"{count} successes at concurrency 6, median {statistics.median(times):.1f} ms, p95 {times[int(count*.95)-1]:.1f} ms")
