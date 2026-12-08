"""Bounded HTTP wrapper for the native SentinelAI drift engine."""
import hashlib
import hmac
import json
import math
import os
import subprocess
from threading import BoundedSemaphore
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
from pydantic import BaseModel, Field, model_validator
from starlette.responses import JSONResponse, Response

app = FastAPI(title="SentinelAI Drift Engine", version="2.0.0")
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


@app.exception_handler(RequestValidationError)
async def invalid_request(_request, _exc):
    # Never echo untrusted input or non-finite floats into a JSON error response.
    return JSONResponse({"detail": "invalid request"}, status_code=422)


Weight = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]
HistogramInput = Annotated[list[Weight], Field(min_length=1, max_length=MAX_BINS)]


class DriftRequest(BaseModel):
    model_id: str = Field(default="default", min_length=1, max_length=128)
    feature_name: str = Field(default="default", min_length=1, max_length=128)
    expected: HistogramInput
    actual: HistogramInput

    @model_validator(mode="after")
    def validate_histograms(self):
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


@app.post("/drift", response_model=DriftResponse)
def compute_drift(req: DriftRequest):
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
        if response.drift_detected:
            DRIFT_DETECTED.inc()
        return response
    finally:
        NATIVE_SLOTS.release()
