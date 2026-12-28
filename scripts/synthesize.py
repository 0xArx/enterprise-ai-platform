"""Create review candidates locally. A model writes questions, never reference answers."""
import argparse
import hashlib
import json
import os
import re
import urllib.request
from pathlib import Path
from urllib.parse import urlparse


def local_url(url):
    parsed = urlparse(url)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"} or parsed.username:
        raise ValueError("Use a loopback Ollama URL")
    return url.rstrip("/") + "/api/generate"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("Model redirects are disabled")


def accept(question, text):
    q = question.strip()
    terms = lambda s: set(re.findall(r"[a-z]{5,}", s.lower()))
    duration = r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|\d+) (?:business )?(?:days?|weeks?|months?|years?|hours?)\b"
    if re.search(duration, q, re.I) or ("within " in text.lower() and "how often" in q.lower()):
        return False
    # Require a majority of content stems to be grounded, allowing question verbs.
    stops = {"often", "which", "where", "should", "would", "before", "after", "frequently",
             "happens", "provide", "caused", "based", "determine", "language", "achieved"}
    stems = lambda value: {re.sub(r"(?:ing|ed|es|s)$", "", t) for t in terms(value) - stops}
    query = stems(q)
    anchors = query & stems(text)
    if len(anchors) < 2 or len(anchors) / max(1, len(query)) < 0.72:
        return False
    return (q.endswith("?") and q.count("?") == 1 and 4 <= len(q.split()) <= 28
            and "\n" not in q and bool(terms(q) & terms(text))
            and set(re.findall(r"\d+", q)) <= set(re.findall(r"\d+", text)))


def generate(path, endpoint, model):
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    seen = set()
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#") or len(line) > 1200:
            continue
        focus = ("Ask how soon, without giving away the duration." if "within" in line else
                 "Ask who must approve the item, without naming the approver." if "approval" in line else
                 "Ask how often, without stating the interval." if "every" in line else
                 "Ask how long, without stating the time." if "years" in line else
                 "Ask a specific question about this fact.")
        payload = {"model": model, "prompt": f"Policy fact: {json.dumps(line)}\n{focus} Only use nouns from the policy.\nQuestion:",
                   "stream": False, "options": {"temperature": 0, "seed": 17}}
        request = urllib.request.Request(local_url(endpoint), json.dumps(payload).encode(),
                                         {"Content-Type": "application/json"})
        with client.open(request, timeout=100) as resp:
            data = json.load(resp)
        question = data["response"].strip().strip('"')
        if accept(question, line) and question.casefold() not in seen:
            seen.add(question.casefold())
            yield dict(question=question, answer=line, source=f"{path.name}#L{i}", model=model,
                       sha256=hashlib.sha256(line.encode()).hexdigest(), review="pending",
                       completion_tokens=data.get("eval_count"))


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("source", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--model", default="policy-writer")
    cli.add_argument("--endpoint", default=os.getenv("OLLAMA_URL", "http://127.0.0.1:11434"))
    args = cli.parse_args()
    rows = list(generate(args.source, args.endpoint, args.model))
    if not rows:
        raise SystemExit("No candidates passed grounding checks")
    os.umask(0o077)
    with args.output.open("x", encoding="utf-8") as output:
        for row in rows:
            print(json.dumps(row, ensure_ascii=False), file=output)
    print(f"{len(rows)} candidates for human review")
