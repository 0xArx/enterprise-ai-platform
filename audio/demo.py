"""Measure local speech round trips on synthetic questions. No data upload."""
import argparse
import http.client
import json
import os
import re
import time
from pathlib import Path

from service import TOKEN_FILE


def words(text):
    return re.findall(r"[a-z0-9]+", text.casefold())


def score(reference, hypothesis):
    """Return Levenshtein word edits and the reference length, for corpus WER."""
    expected, actual = words(reference), words(hypothesis)
    if not expected:
        raise ValueError("Need an English reference")
    previous = list(range(len(actual) + 1))
    for i, word in enumerate(expected, 1):
        current = [i]
        for j, guess in enumerate(actual, 1):
            current.append(min(current[j - 1] + 1, previous[j] + 1,
                               previous[j - 1] + int(word != guess)))
        previous = current
    return previous[-1], len(expected)


def request(port, key, path, payload):
    binary = isinstance(payload, bytes)
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=100)
    try:
        conn.request("POST", path, payload if binary else json.dumps(payload).encode(),
                     {"Authorization": "Bearer " + key,
                      "Content-Type": "audio/wav" if binary else "application/json"})
        reply = conn.getresponse()
        if reply.status != 200:
            raise RuntimeError(f"{path} returned HTTP {reply.status}")
        body = reply.read()
        return body if reply.getheader("Content-Type") == "audio/wav" else json.loads(body)
    finally:
        conn.close()


def platform_key():
    if os.environ.get("API_TOKEN"):
        return os.environ["API_TOKEN"]
    settings = Path(__file__).resolve().parent.parent / ".env"
    return dict(line.split("=", 1) for line in settings.read_text().splitlines()
                if line.startswith("API_TOKEN="))["API_TOKEN"]


def evaluate(rows, out, port, api_port):
    key = TOKEN_FILE.read_text().strip()
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    results = []
    total_edits = total_words = 0
    for number, row in enumerate(rows, 1):
        question = row["question"]
        start = time.monotonic()
        audio = request(port, key, "/speak", {"text": question})
        (out / f"question-{number}.wav").write_bytes(audio)
        tts = time.monotonic() - start
        start = time.monotonic()
        transcript = request(port, key, "/transcribe", audio)["text"]
        stt = time.monotonic() - start
        edits, count = score(question, transcript)
        total_edits += edits
        total_words += count
        entry = {"source": row["source"], "model": row["model"], "question": question,
                 "transcript": transcript, "edits": edits, "words": count,
                 "tts_ms": round(tts * 1000), "stt_ms": round(stt * 1000)}
        if api_port:
            result = request(api_port, platform_key(), "/ask", {"question": transcript})
            entry["mode"] = result["mode"]
            entry["evidence_hit"] = any(row["answer"] in s["text"] for s in result["sources"])
            answer = result["answer"]
        else:
            entry["mode"] = "reference"
            answer = row["answer"]
        # An answer is spoken separately. It never enters the STT request or prompt.
        if number == 1:
            entry["spoken_answer"] = answer
            (out / "answer-1.wav").write_bytes(request(port, key, "/speak", {"text": answer}))
        results.append(entry)
    if not results:
        raise ValueError("No synthetic examples supplied")
    summary = {"questions": len(results), "edits": total_edits, "words": total_words,
               "wer": total_edits / total_words}
    if api_port:
        summary["evidence_hits"] = sum(row["evidence_hit"] for row in results)
    (out / "report.json").write_text(json.dumps({"summary": summary, "samples": results},
                                               ensure_ascii=False, indent=2) + "\n")
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("jsonl", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--port", type=int, default=18765)
    cli.add_argument("--api-port", type=int, help="Optionally ask the loopback document API")
    opts = cli.parse_args()
    os.umask(0o077)
    with opts.jsonl.open(encoding="utf-8") as stream:
        rows = (json.loads(line) for line in stream if line.strip())
        print(json.dumps(evaluate(rows, opts.output, opts.port, opts.api_port)))
