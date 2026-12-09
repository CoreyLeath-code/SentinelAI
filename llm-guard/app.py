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
import json
import logging
import os
import re
import time
import uuid
from urllib.parse import urlsplit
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

app = FastAPI(title="SentinelAI LLM Guard", version="1.1.0", docs_url=None, redoc_url=None, openapi_url=None)
MAX_BODY_BYTES = 128 * 1024
MAX_UPSTREAM_BYTES = 64 * 1024
MAX_UPSTREAM_SECONDS = 30
MAX_SUMMARY_CHARS = 4000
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

HTTP_REQUESTS = Counter("llm_guard_http_requests_total", "Operation requests by HTTP response code", ["code"])
HTTP_DURATION = Histogram(
    "llm_guard_http_request_seconds", "Operation request duration including authentication",
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 2.5, 5, 7.5, 10, 15, 20, 30, 60),
)


class OperationMetrics:
    """Observe only the fixed operation route; never label by request data."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] != "/summarize" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        started = time.monotonic()
        request_id = uuid.uuid4().hex
        code = 500
        completed = False
        response_started = False

        async def observe(message):
            nonlocal code, response_started
            if message["type"] == "http.response.start":
                code = message["status"]
                response_started = True
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"x-request-id"]
                message = {**message, "headers": headers + [(b"x-request-id", request_id.encode("ascii"))]}
            await send(message)

        try:
            await self.app(scope, receive, observe)
            completed = response_started
        except Exception:
            if response_started:
                raise
            # Do not echo an exception or payload into a response or request log.
            await JSONResponse({"detail": "internal service error"}, status_code=500)(scope, receive, observe)
        finally:
            elapsed = time.monotonic() - started
            HTTP_REQUESTS.labels(code=str(code) if 100 <= code <= 599 else "other").inc()
            HTTP_DURATION.observe(elapsed)
            print(json.dumps({
                "event": "operation_completed", "service": "llm-guard", "operation": "summarize",
                "request_id": request_id, "status": code, "duration_ms": round(elapsed * 1000, 3),
                "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "completed": completed,
            }), flush=True)


app.add_middleware(OperationMetrics)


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
        return psycopg2.connect(DATABASE_URL, connect_timeout=5, options="-c statement_timeout=5000 -c lock_timeout=3000")
    except Exception:
        return None


# Only fixed labels leave the service. Never interpolate free-form telemetry,
# user instructions, incident identifiers, or credentials into a model prompt.
SIGNALS = {
    "distribution_shift": ("drift", "psi", "distribution shift"),
    "latency": ("latency", "timeout", "slow"),
    "errors": ("error", "exception", "failed"),
    "resource_pressure": ("memory", "cpu", "gpu", "resource"),
    "availability": ("unavailable", "outage", "connection refused"),
}
SENSITIVE_OUTPUT = re.compile(
    r"(?i)\b(?:bearer\s+[^\s,;]+|(?:password|passwd|secret|api[_ -]?key|token)"
    r"\s*[:=]\s*[^\s,;]+|[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,})"
)


def _signal_labels(log_data: str) -> list[str]:
    normalized = log_data.casefold()
    return [label for label, terms in SIGNALS.items() if any(term in normalized for term in terms)]


def _ollama_origin() -> Optional[str]:
    """Allow only an operator-configured HTTP(S) origin, never a request URL."""
    try:
        url = urlsplit(OLLAMA_HOST)
        if url.scheme not in {"http", "https"} or not url.hostname:
            return None
        if url.username or url.password or url.path not in {"", "/"} or url.query or url.fragment:
            return None
        _ = url.port
        return f"{url.scheme}://{url.netloc}"
    except ValueError:
        return None


def _ollama_summarize(log_data: str) -> Optional[str]:
    """Send only allowlisted signals and bound the upstream response."""
    origin = _ollama_origin()
    if not origin:
        return None
    labels = _signal_labels(log_data)
    signal_json = json.dumps(labels)
    prompt = (
        "Provide an advisory incident summary in 2-3 sentences. "
        "These coarse signals are not confirmed root causes. "
        f"Recommend manual verification; do not invent details. Signals: {signal_json}"
    )
    deadline = time.monotonic() + MAX_UPSTREAM_SECONDS
    try:
        with requests.post(
            f"{origin}/api/generate",
            json={"model": LLM_MODEL, "prompt": prompt, "stream": False,
                  "options": {"num_predict": 256}},
            timeout=(5, 5),
            allow_redirects=False,
            stream=True,
            headers={"Accept-Encoding": "identity"},
        ) as resp:
            if resp.status_code != 200:
                return None
            if resp.headers.get("Content-Encoding", "identity").lower() != "identity":
                return None
            length = resp.headers.get("Content-Length")
            if length is not None and not 0 <= int(length) <= MAX_UPSTREAM_BYTES:
                return None
            body = bytearray()
            for chunk in resp.iter_content(chunk_size=1024):
                if time.monotonic() >= deadline or len(body) + len(chunk) > MAX_UPSTREAM_BYTES:
                    return None
                body.extend(chunk)
            if time.monotonic() >= deadline:
                return None
            data = json.loads(body)
            result = data.get("response") if isinstance(data, dict) else None
            if not isinstance(result, str) or not result.strip():
                return None
            return SENSITIVE_OUTPUT.sub("[REDACTED]", result)[:MAX_SUMMARY_CHARS]
    except (requests.RequestException, ValueError, RecursionError):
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
                logger.warning("Failed to persist advisory summary")
                conn.rollback()
            finally:
                conn.close()

    return SummarizeResponse(incident_id=req.incident_id, summary=summary, model_used=model_used)
