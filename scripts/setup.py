from pathlib import Path
import os
import secrets

os.umask(0o077)
file = Path(".env")
if not file.exists():
    with file.open("x") as out:
        for key in ["API_TOKEN", "PGPASSWORD", "REDIS_PASSWORD", "MODEL_TOKEN"]:
            print(key + "=" + secrets.token_hex(24), file=out)
    print("Generated local-only .env")
