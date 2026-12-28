"""One isolated document collection per deployment. API and worker run in separate pods."""
import asyncio
import hashlib
import json
import os
import secrets
import threading
import time
import uuid
from contextlib import asynccontextmanager

import psycopg
import redis
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from pydantic import BaseModel, Field, field_validator

from . import store
from .retrieval import chunks, embed, infer, terms

ROLE = os.getenv("ROLE", "api")
TOKEN = os.environ["API_TOKEN"]
if len(TOKEN) < 24 or ROLE not in {"worker", "api"}:
    raise RuntimeError("Invalid role or short API_TOKEN")
cache = store.queue()
latency = Histogram("platform_request_seconds", "API latency", ["route", "status"])
inference = Histogram("platform_inference_seconds", "Answer latency", ["mode"])
tokens = Counter("platform_tokens", "Reported model tokens")
jobs = Counter("platform_jobs", "Index attempts", ["result"])
depth = Gauge("platform_queue_depth", "Waiting document IDs")
stop = threading.Event()
heartbeat = time.monotonic()


def worker():
    global heartbeat
    next_dispatch = 0
    while not stop.is_set():
        try:
            if time.monotonic() >= next_dispatch:
                store.dispatch(cache)
                next_dispatch = time.monotonic() + 5
            item = cache.brpop("index", timeout=1)
            if item:
                result = "indexed" if store.index(uuid.UUID(item[1])) else "duplicate"
                jobs.labels(result).inc()
                print(json.dumps({"event": "index", "result": result}))
        except Exception as error:
            jobs.labels("error").inc()
            print(json.dumps({"event": "index_error", "type": type(error).__name__}))
            stop.wait(2)
        heartbeat = time.monotonic()


@asynccontextmanager
async def lifecycle(app):
    for attempt in range(25):
        try:
            await asyncio.to_thread(store.migrate)
            break
        except psycopg.OperationalError:
            if attempt == 24:
                raise
            print(json.dumps({"event": "waiting_for_database", "retry": attempt + 1}))
            await asyncio.sleep(2)
    if ROLE == "worker":
        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
    yield
    stop.set()
    if ROLE == "worker":
        thread.join(timeout=15)


app = FastAPI(title="Policy evidence", lifespan=lifecycle, docs_url=None, redoc_url=None, openapi_url=None)
if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    provider = TracerProvider()
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    FastAPIInstrumentor.instrument_app(app, tracer_provider=provider, excluded_urls="livez,readyz,metrics")


@app.middleware("http")
async def record(request: Request, call_next):
    started = time.monotonic()
    try:
        result = await call_next(request)
    except Exception as exc:
        print(json.dumps({"event": "request_error", "type": type(exc).__name__}))
        result = Response(status_code=500)
    route = getattr(request.scope.get("route"), "path", "unknown")
    if route not in ("/livez", "/readyz", "/metrics"):
        elapsed = time.monotonic() - started
        latency.labels(route, result.status_code).observe(elapsed)
        print(json.dumps({"route": route, "status": result.status_code, "ms": round(elapsed * 1000)}))
    return result


def auth(authorization: str = Header("")):
    if ROLE != "api" or not secrets.compare_digest(authorization.encode(), ("Bearer " + TOKEN).encode()):
        raise HTTPException(401, "Bearer token required")


@app.get("/livez")
def live():
    if ROLE == "worker" and time.monotonic() - heartbeat > 90:
        raise HTTPException(503, "Stalled worker")
    return {"role": ROLE}


@app.get("/readyz")
def ready():
    try:
        with store.connect() as db:
            db.execute("SELECT 1")
        cache.ping()
    except (psycopg.Error, redis.RedisError):
        raise HTTPException(503, "Dependency unavailable")
    return live()


@app.get("/metrics")
def metrics():
    try:
        depth.set(cache.llen("index"))
    except redis.RedisError:
        depth.set(float("nan"))
    return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})


class Document(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=60000)

    @field_validator("text")
    @classmethod
    def meaningful(cls, value):
        parts = list(chunks(value))
        if not terms(value) or len(parts) > 300 or "\x00" in value:
            raise ValueError("Need usable text with at most 300 passages")
        return value


class Query(BaseModel):
    question: str = Field(min_length=3, max_length=600)


@app.post("/documents", dependencies=[Depends(auth)], status_code=202)
def submit(doc: Document):
    digest = hashlib.sha256(doc.text.encode()).hexdigest()
    with store.connect() as db:
        item = db.execute("""
          INSERT INTO documents(id,title,body,digest) VALUES (%s,%s,%s,%s)
          ON CONFLICT (digest) DO UPDATE SET digest = excluded.digest RETURNING id
        """, (uuid.uuid4(), doc.title, doc.text, digest)).fetchone()[0]
    # DB commit precedes notification. A worker repairs interrupted notifications.
    try:
        store.dispatch(cache)
    except redis.RedisError:
        pass
    return {"id": item}


@app.get("/documents/{doc}", dependencies=[Depends(auth)])
def status(doc: uuid.UUID):
    with store.connect() as db:
        item = db.execute("SELECT title,ready FROM documents WHERE id=%s", (doc,)).fetchone()
    if not item:
        raise HTTPException(404, "Unknown document")
    return {"title": item[0], "ready": item[1]}


@app.post("/ask", dependencies=[Depends(auth)])
def ask(query: Query):
    with store.connect() as db:
        rows = db.execute("""
          SELECT title,position,content,1 - (embedding <=> %s::vector) AS score
          FROM passages JOIN documents ON documents.id=passages.document
          WHERE ready ORDER BY score DESC, document, position LIMIT 5
        """, (str(embed(query.question)),)).fetchall()
    matches = [{"title": title, "passage": pos, "text": text} for title, pos, text, score in rows
               if score > 0.13 and set(terms(query.question)) & set(terms(text))][:3]
    if not matches:
        return {"answer": "No matching evidence.", "sources": [], "mode": "abstain"}
    started = time.monotonic()
    try:
        answer, used, mode = infer(query.question, matches)
    except (OSError, KeyError, ValueError, IndexError):
        inference.labels("failure").observe(time.monotonic() - started)
        raise HTTPException(502, "Inference unavailable")
    inference.labels(mode).observe(time.monotonic() - started)
    tokens.inc(used)
    return {"answer": answer, "sources": matches, "mode": mode}
