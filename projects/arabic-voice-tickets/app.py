import hashlib
import hmac
import io
import os
import sqlite3
import time
import uuid
import wave
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from faster_whisper import WhisperModel
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from routing import Router

DB = Path(os.getenv("TICKET_DB", "/data/tickets.sqlite3"))
LIMIT = 8 * 1024 * 1024


@contextmanager
def database():
    conn = sqlite3.connect(DB, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


@asynccontextmanager
async def lifespan(app):
    if not os.getenv("TICKET_API_TOKEN"):
        raise RuntimeError("Configure TICKET_API_TOKEN")
    DB.parent.mkdir(parents=True, exist_ok=True)
    with database() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("""CREATE TABLE IF NOT EXISTS tickets (
            id TEXT PRIMARY KEY, idem TEXT UNIQUE, digest TEXT, transcript TEXT,
            destination TEXT, suggestion TEXT, confidence REAL, asr_ms INTEGER,
            reviewed INTEGER DEFAULT 0)""")
    app.state.router = Router()
    app.state.asr = WhisperModel(os.getenv("WHISPER_MODEL", "small"), device="cpu", compute_type="int8",
                                cpu_threads=int(os.getenv("WHISPER_THREADS", "2")))
    import asyncio
    app.state.slot = asyncio.Semaphore(1)
    yield


app = FastAPI(title="Arabic Voice Ticket Router", lifespan=lifespan)


def authorize(authorization: str = Header(default="")):
    expected = "Bearer " + os.environ["TICKET_API_TOKEN"]
    if not hmac.compare_digest(authorization.encode(), expected.encode()):
        raise HTTPException(401, "Invalid token", headers={"WWW-Authenticate": "Bearer"})


def public(row):
    return {k: row[k] for k in ("id", "transcript", "destination", "suggestion", "confidence", "asr_ms", "reviewed")}


def validate_wav(payload):
    try:
        with wave.open(io.BytesIO(payload)) as audio:
            frames = audio.getnframes()
            width = audio.getsampwidth()
            if (audio.getnchannels() != 1 or width != 2 or not 8000 <= audio.getframerate() <= 48000
                    or not 0 < frames / audio.getframerate() <= 60 or len(audio.readframes(frames)) != frames * width):
                raise ValueError
    except (wave.Error, EOFError, ValueError, ZeroDivisionError):
        raise HTTPException(422, "Expected up to 60 seconds of mono PCM16 WAV")


def transcribe(payload, key):
    digest = hashlib.sha256(payload).hexdigest()
    with database() as conn:
        existing = conn.execute("SELECT * FROM tickets WHERE idem=?", (key,)).fetchone()
    if existing:
        if digest != existing["digest"]:
            raise HTTPException(409, "Idempotency key already used for different audio")
        return public(existing)
    validate_wav(payload)
    start = time.perf_counter()
    segments, _ = app.state.asr.transcribe(io.BytesIO(payload), language="ar", beam_size=3,
                                           condition_on_previous_text=False)
    text = " ".join(s.text.strip() for s in segments).strip()
    elapsed = round((time.perf_counter() - start) * 1000)
    route = app.state.router.route(text)
    ticket_id = str(uuid.uuid4())
    with database() as conn:
        conn.execute("""INSERT INTO tickets (id,idem,digest,transcript,destination,suggestion,confidence,asr_ms)
                        VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(idem) DO NOTHING""",
                     (ticket_id, key, digest, text, route["destination"], route["suggestion"], route["confidence"], elapsed))
        row = conn.execute("SELECT * FROM tickets WHERE idem=?", (key,)).fetchone()
        if row["digest"] != digest:
            raise HTTPException(409, "Conflicting retry")
        return public(row)


@app.get("/ready")
def ready():
    with database() as conn:
        conn.execute("SELECT 1")
    return {"ready": True}


@app.post("/tickets", dependencies=[Depends(authorize)])
async def create(request: Request, idempotency_key: str = Header(min_length=1, max_length=128)):
    if app.state.slot.locked():
        raise HTTPException(429, "Inference busy", headers={"Retry-After": "2"})
    async with app.state.slot:
        payload = bytearray()
        async for chunk in request.stream():
            if len(payload) + len(chunk) > LIMIT:
                raise HTTPException(413, "Audio exceeds size limit")
            payload.extend(chunk)
        return await run_in_threadpool(transcribe, bytes(payload), idempotency_key)


class Decision(BaseModel):
    destination: Literal["billing", "delivery", "account"]


@app.patch("/tickets/{ticket_id}", dependencies=[Depends(authorize)])
def review(ticket_id: str, decision: Decision):
    with database() as conn:
        result = conn.execute("UPDATE tickets SET destination=?, reviewed=1 WHERE id=?", (decision.destination, ticket_id))
        if not result.rowcount:
            raise HTTPException(404, "Unknown ticket")
        return public(conn.execute("SELECT * FROM tickets WHERE id=?", (ticket_id,)).fetchone())


@app.get("/tickets/{ticket_id}", dependencies=[Depends(authorize)])
def get_ticket(ticket_id: str):
    with database() as conn:
        row = conn.execute("SELECT * FROM tickets WHERE id=?", (ticket_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Unknown ticket")
        return public(row)


@app.get("/review-queue", dependencies=[Depends(authorize)])
def review_queue(after: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100)):
    with database() as conn:
        rows = conn.execute("""SELECT rowid AS cursor,* FROM tickets
            WHERE destination='review' AND reviewed=0 AND rowid>? ORDER BY rowid LIMIT ?""",
            (after, limit)).fetchall()
    return {"tickets": [public(row) for row in rows],
            "next_cursor": rows[-1]["cursor"] if len(rows) == limit else None}
