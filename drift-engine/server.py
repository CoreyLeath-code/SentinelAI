"""Bounded HTTP wrapper for the native SentinelAI drift engine."""
import hashlib
import hmac
import json
import math
import os
import subprocess
import time
import uuid
from datetime import timedelta, timezone
from threading import BoundedSemaphore
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
import psycopg2
from psycopg2.extras import Json
from starlette.responses import JSONResponse, Response

app = FastAPI(title="SentinelAI Drift Engine", version="2.0.0", docs_url=None, redoc_url=None, openapi_url=None)
MAX_BINS = 4096
MAX_BODY_BYTES = 1024 * 1024
BINARY = os.path.join(os.path.dirname(__file__), "drift_engine")
NATIVE_SLOTS = BoundedSemaphore(4)
DRIFT_DETECTED = Counter("drift_detected_total", "Number of drift events detected")
DRIFT_LATENCY = Histogram("drift_compute_seconds", "Drift computation latency")

class DriftBodyLimit:
    """Bound bytes before JSON decoding, including requests without Content-Length."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] != "/drift" or scope["method"] != "POST":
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


app.add_middleware(DriftBodyLimit)


class ServiceAuth:
    """Check service credentials before reading or validating a request body."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] != "/drift" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        mode = os.getenv("DRIFT_AUTH_MODE", "required")
        token = os.getenv("DRIFT_BEARER_TOKEN", "")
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

HTTP_REQUESTS = Counter("drift_http_requests_total", "Operation requests by HTTP response code", ["code"])
HTTP_DURATION = Histogram(
    "drift_http_request_seconds", "Operation request duration including authentication",
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 2.5, 5, 7.5, 10, 15, 20, 30, 60),
)


class OperationMetrics:
    """Observe only the fixed operation route; never label by request data."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] != "/drift" or scope["method"] != "POST":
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
                "event": "operation_completed", "service": "drift-engine", "operation": "drift",
                "request_id": request_id, "status": code, "duration_ms": round(elapsed * 1000, 3),
                "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "completed": completed,
            }), flush=True)


app.add_middleware(OperationMetrics)


@app.exception_handler(RequestValidationError)
async def invalid_request(_request, _exc):
    # Never echo untrusted input or non-finite floats into a JSON error response.
    return JSONResponse({"detail": "invalid request"}, status_code=422)


Weight = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]
HistogramInput = Annotated[list[Weight], Field(min_length=1, max_length=MAX_BINS)]


Identity = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._-]+$")]


class DriftPersistence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: Identity
    model_version: Identity
    baseline_version: Identity
    bin_schema_version: Identity
    window_start: AwareDatetime
    window_end: AwareDatetime

    @model_validator(mode="after")
    def validate_window(self):
        if not timedelta(0) < self.window_end - self.window_start <= timedelta(days=31):
            raise ValueError("invalid observation window")
        return self


class DriftRequest(BaseModel):
    model_id: str = Field(default="default", min_length=1, max_length=128)
    feature_name: str = Field(default="default", min_length=1, max_length=128)
    expected: HistogramInput
    actual: HistogramInput
    persistence: DriftPersistence | None = None

    @model_validator(mode="after")
    def validate_histograms(self):
        if self.persistence and any(not s.strip() or any(ord(c) < 32 or ord(c) == 127 for c in s) for s in (self.model_id, self.feature_name)):
            raise ValueError("invalid persisted identity")
        if len(self.expected) != len(self.actual):
            raise ValueError("histograms must have equal length")
        for weights in (self.expected, self.actual):
            total = sum(weights)
            if not math.isfinite(total) or total <= 0:
                raise ValueError("histogram total must be positive and finite")
        return self


class DriftResponse(BaseModel):
    model_id: str
    feature_name: str
    psi: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    ks_stat: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
    drift_detected: bool
    contract_version: Literal[2]
    psi_threshold: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    ks_threshold: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
    persisted_event_id: str | None = None


@app.get("/health")
def health():
    return {"status": "ok", "service": "drift-engine"}


@app.get("/ready")
def ready():
    if not os.path.isfile(BINARY) or not os.access(BINARY, os.X_OK):
        raise HTTPException(status_code=503, detail="native engine unavailable")
    return {"status": "ready"}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


def persist_drift(req: DriftRequest, response: DriftResponse) -> bool:
    """Store the immutable baseline and event in one transaction; return whether new."""
    meta = req.persistence
    if meta is None:
        return False
    dsn = os.getenv("DRIFT_DATABASE_URL", "")
    if os.getenv("DRIFT_PERSISTENCE_ENABLED", "false") != "true" or not dsn:
        raise HTTPException(status_code=503, detail="drift persistence unavailable")
    key = (req.model_id, meta.model_version, req.feature_name, meta.baseline_version)
    start = meta.window_start.astimezone(timezone.utc)
    end = meta.window_end.astimezone(timezone.utc)
    digest = hashlib.sha256(json.dumps({
        "key": key, "schema": meta.bin_schema_version, "expected": req.expected,
        "actual": req.actual, "start": start.isoformat(), "end": end.isoformat(),
        "contract": response.contract_version, "psi_threshold": response.psi_threshold,
        "ks_threshold": response.ks_threshold,
    }, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    conn = None
    try:
        conn = psycopg2.connect(dsn, connect_timeout=3,
                                options="-c statement_timeout=3000 -c lock_timeout=2000")
        with conn:
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO public.drift_baseline_versions
                        (model_id,model_version,feature_name,baseline_version,bin_schema_version,histogram)
                    VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING
                """, (*key, meta.bin_schema_version, Json(req.expected)))
                cur.execute("""
                    SELECT bin_schema_version,histogram FROM public.drift_baseline_versions
                    WHERE model_id=%s AND model_version=%s AND feature_name=%s AND baseline_version=%s
                """, key)
                stored = cur.fetchone()
                if stored is None or stored[0] != meta.bin_schema_version or stored[1] != req.expected:
                    raise HTTPException(status_code=409, detail="baseline version conflict")
                cur.execute("""
                    INSERT INTO public.drift_scores
                        (model_id,model_version,feature_name,baseline_version,bin_schema_version,
                         event_id,payload_sha256,window_start,window_end,contract_version,
                         psi,ks_stat,drift_detected,psi_threshold,ks_threshold)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (event_id) DO NOTHING
                """, (*key, meta.bin_schema_version, meta.event_id, digest, start, end,
                      response.contract_version, response.psi, response.ks_stat,
                      response.drift_detected, response.psi_threshold, response.ks_threshold))
                inserted = cur.rowcount == 1
                if not inserted:
                    cur.execute("SELECT payload_sha256 FROM public.drift_scores WHERE event_id=%s",
                                (meta.event_id,))
                    existing = cur.fetchone()
                    if existing is None or existing[0] != digest:
                        raise HTTPException(status_code=409, detail="drift event identity conflict")
        return inserted
    except psycopg2.Error:
        raise HTTPException(status_code=503, detail="drift persistence unavailable") from None
    finally:
        if conn is not None:
            conn.close()


@app.post("/drift", response_model=DriftResponse, response_model_exclude_none=True)
def compute_drift(req: DriftRequest):
    if req.persistence and (os.getenv("DRIFT_PERSISTENCE_ENABLED", "false") != "true" or not os.getenv("DRIFT_DATABASE_URL")):
        raise HTTPException(status_code=503, detail="drift persistence unavailable")
    payload = json.dumps({"expected": req.expected, "actual": req.actual}, allow_nan=False)
    if not NATIVE_SLOTS.acquire(blocking=False):
        raise HTTPException(status_code=503, detail="native engine busy")
    try:
        with DRIFT_LATENCY.time():
            try:
                proc = subprocess.run(
                    [BINARY],
                    input=payload.encode(),
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
            except OSError:
                raise HTTPException(status_code=503, detail="native engine unavailable") from None
            except subprocess.TimeoutExpired:
                raise HTTPException(status_code=504, detail="native engine timed out") from None
        if proc.returncode == 2:
            raise HTTPException(status_code=422, detail="histogram outside supported numeric range")
        if proc.returncode == 3:
            raise HTTPException(status_code=503, detail="invalid drift configuration")
        if proc.returncode != 0:
            raise HTTPException(status_code=502, detail="native engine failed")
        try:
            result = json.loads(proc.stdout)
            response = DriftResponse(
                model_id=req.model_id,
                feature_name=req.feature_name,
                psi=result["psi"],
                ks_stat=result["ks_stat"],
                drift_detected=result["drift_detected"],
                contract_version=result["contract_version"],
                psi_threshold=result["psi_threshold"],
                ks_threshold=result["ks_threshold"],
            )
        except (ValueError, KeyError, TypeError):
            raise HTTPException(status_code=502, detail="invalid native engine response") from None
        inserted = persist_drift(req, response) if req.persistence else True
        if req.persistence:
            response.persisted_event_id = req.persistence.event_id
        if response.drift_detected and inserted:
            DRIFT_DETECTED.inc()
        return response
    finally:
        NATIVE_SLOTS.release()
