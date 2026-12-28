"""Load an operator-selected UTF-8 runbook through the actual API."""
import argparse
import time
from pathlib import Path
from check import call

if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("file", type=Path)
    args = cli.parse_args()
    doc = call("/documents", {"title": args.file.name, "text": args.file.read_text(encoding="utf-8")})
    for _ in range(90):
        state = call("/documents/" + doc["id"])
        if state["ready"]:
            print(state)
            break
        time.sleep(1)
    else:
        raise SystemExit("Index is still pending")
