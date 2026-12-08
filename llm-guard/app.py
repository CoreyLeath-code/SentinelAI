"""
LLM Guard service — incident summarization using Ollama (optional).

If Ollama is unreachable the service falls back to a rule-based stub so
the rest of the stack keeps running without a local LLM.

Endpoints:
  POST /summarize  — summarize an incident
  GET  /health     — liveness probe
  GET  /metrics    — Prometheus metrics
"""
import hashlib
import hmac
import logging
import os
from typing import Optional
from threading import BoundedSemaphore

import psycopg2
import psycopg2.extras
import requests
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
from pydantic import BaseModel, Field
from starlette.responses import JSONResponse, Response

logger = logging.getLogger(__name__)

app = FastAPI(title="SentinelAI LLM Guard", version="1.1.0")
MAX_BODY_BYTES = 128 * 1024
SUMMARY_SLOTS = BoundedSemaphore(4)


class SummaryBodyLimit:
    """Limit request bytes before decoding, including chunked bodies."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] != "/summarize" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > MAX_BODY_BYTES:
                await JSONResponse({"detail": "request too large"}, status_code=413)(scope, receive, send)
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break
        replayed = False

        async def replay():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


app.add_middleware(SummaryBodyLimit)


class ServiceAuth:
    """Check service credentials before reading or validating a request body."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] != "/summarize" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        mode = os.getenv("GUARD_AUTH_MODE", "required")
        token = os.getenv("GUARD_BEARER_TOKEN", "")
        if mode == "local":
            await self.app(scope, receive, send)
            return
        valid_length = 32 <= len(token) <= 512
        valid_characters = token.isascii() and all(c.isprintable() and not c.isspace() for c in token)
        if mode != "required" or not valid_length or not valid_characters:
            await JSONResponse({"detail": "service authentication unavailable"}, status_code=503)(
                scope, receive, send
            )
            return
        headers = [value for name, value in scope["headers"] if name.lower() == b"authorization"]
        scheme, separator, supplied = headers[0].partition(b" ") if len(headers) == 1 else (b"", b"", b"")
        valid_header = bool(separator) and scheme.lower() == b"bearer" and len(supplied) <= 512
        valid_token = valid_header and hmac.compare_digest(
            hashlib.sha256(supplied).digest(), hashlib.sha256(token.encode("ascii")).digest()
        )
        if not valid_token:
            await JSONResponse({"detail": "unauthorized"}, status_code=401,
                               headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"})(
                scope, receive, send
            )
            return
        await self.app(scope, receive, send)


app.add_middleware(ServiceAuth)


@app.exception_handler(RequestValidationError)
async def invalid_request(_request, _exc):
    return JSONResponse({"detail": "invalid request"}, status_code=422)


SUMMARIES_TOTAL   = Counter("llm_guard_summaries_total", "Total summaries generated", ["method"])
SUMMARY_LATENCY   = Histogram("llm_guard_summary_seconds", "Summary latency in seconds")

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://ollama:11434")
LLM_MODEL   = os.getenv("LLM_MODEL", "llama2")
DATABASE_URL = os.getenv("DATABASE_URL", "")
WAREHOUSE_MODE = os.getenv("WAREHOUSE_MODE", "postgres")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_db():
    if WAREHOUSE_MODE != "postgres" or not DATABASE_URL:
        return None
    try:
        return psycopg2.connect(DATABASE_URL, connect_timeout=5)
    except Exception:
        return None


def _ollama_summarize(log_data: str) -> Optional[str]:
    """Call Ollama; return None if unavailable."""
    prompt = (
        "Analyze the following AI inference logs and provide a concise root-cause summary "
        "in 2-3 sentences:\n\n" + log_data
    )
    try:
        resp = requests.post(
            f"{OLLAMA_HOST}/api/generate",
            json={"model": LLM_MODEL, "prompt": prompt, "stream": False},
            timeout=(5, 30),
            allow_redirects=False,
        )
        if resp.status_code == 200:
            data = resp.json()
            result = data.get("response") if isinstance(data, dict) else None
            return result[:16000] if isinstance(result, str) else None
    except (requests.RequestException, ValueError):
        pass
    return None


def _stub_summarize(log_data: str) -> str:
    """Simple rule-based fallback when Ollama is not available."""
    if "psi" in log_data.lower() or "drift" in log_data.lower():
        return "Feature distribution shift detected. Baseline may need refreshing."
    if "latency" in log_data.lower():
        return "Elevated latency observed. Check resource utilization and upstream dependencies."
    return "Anomaly detected in inference pipeline. Manual review recommended."


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class SummarizeRequest(BaseModel):
    incident_id: Optional[int] = Field(default=None, gt=0)
    log_data: str = Field(min_length=1, max_length=16000)
    persist: bool = True


class SummarizeResponse(BaseModel):
    incident_id: Optional[int]
    summary: str
    model_used: str


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/health")
def health():
    return {"status": "ok", "service": "llm-guard"}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/summarize", response_model=SummarizeResponse)
def summarize(req: SummarizeRequest):
    if not SUMMARY_SLOTS.acquire(blocking=False):
        raise HTTPException(status_code=503, detail="summary engine busy")
    try:
        return _summarize(req)
    finally:
        SUMMARY_SLOTS.release()


def _summarize(req: SummarizeRequest):
    with SUMMARY_LATENCY.time():
        summary = _ollama_summarize(req.log_data)
        if summary:
            model_used = LLM_MODEL
            SUMMARIES_TOTAL.labels(method="ollama").inc()
        else:
            summary = _stub_summarize(req.log_data)
            model_used = "stub"
            SUMMARIES_TOTAL.labels(method="stub").inc()

    if req.persist and req.incident_id is not None and WAREHOUSE_MODE == "postgres":
        conn = _get_db()
        if conn:
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "INSERT INTO incident_summaries (incident_id, summary, model_used) VALUES (%s, %s, %s)",
                        (req.incident_id, summary, model_used),
                    )
                conn.commit()
            except Exception:
                logger.exception(
                    "Failed to persist summary for incident_id=%s", req.incident_id
                )
                conn.rollback()
            finally:
                conn.close()

    return SummarizeResponse(incident_id=req.incident_id, summary=summary, model_used=model_used)
