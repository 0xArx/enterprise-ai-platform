import os
from functools import lru_cache

import psycopg
import redis

from .retrieval import chunks, embed


@lru_cache
def identity():
    from azure.identity import DefaultAzureCredential
    return DefaultAzureCredential()


def connect():
    params = {}
    if os.getenv("PG_USE_ENTRA") == "true":
        params["password"] = identity().get_token("https://ossrdbms-aad.database.windows.net/.default").token
    return psycopg.connect(connect_timeout=4, options="-c statement_timeout=15000", **params)


def queue():
    return redis.Redis(host=os.environ["REDIS_HOST"], password=os.environ["REDIS_PASSWORD"],
                       socket_timeout=5, socket_connect_timeout=3, decode_responses=True)


def migrate():
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(92101)")
        if os.getenv("PG_USE_ENTRA") != "true":
            db.execute("CREATE EXTENSION IF NOT EXISTS vector")
        db.execute("""
          CREATE TABLE IF NOT EXISTS documents (
              id uuid PRIMARY KEY, title text NOT NULL, body text NOT NULL, digest text UNIQUE NOT NULL,
              created timestamptz NOT NULL DEFAULT now(), notified timestamptz, ready boolean DEFAULT false)
        """)
        db.execute("""
          CREATE TABLE IF NOT EXISTS passages (
              document uuid REFERENCES documents ON DELETE CASCADE, position int, content text NOT NULL,
              embedding vector(384) NOT NULL, PRIMARY KEY(document, position))
        """)


def dispatch(cache):
    # Requeue stalled work after an interrupted consumer or Redis restart.
    with connect() as db:
        rows = db.execute("""
          SELECT id FROM documents WHERE NOT ready AND
            (notified IS NULL OR notified < now() - INTERVAL '45 seconds')
          ORDER BY created LIMIT 50 FOR UPDATE SKIP LOCKED
        """).fetchall()
        for (doc,) in rows:
            cache.lpush("index", str(doc))
            db.execute("UPDATE documents SET notified = now() WHERE id = %s", (doc,))


def index(doc):
    with connect() as db:
        row = db.execute("SELECT body FROM documents WHERE id=%s AND NOT ready FOR UPDATE", (doc,)).fetchone()
        if not row:
            return False
        with db.cursor() as cur:
            cur.executemany("INSERT INTO passages VALUES (%s,%s,%s,%s::vector)",
                            [(doc, i, t, str(embed(t))) for i, t in enumerate(chunks(row[0]), 1)])
        db.execute("UPDATE documents SET ready=true WHERE id=%s", (doc,))
    return True
