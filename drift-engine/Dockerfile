ARG PYTHON_RUNTIME_BASE=python:3.11-alpine@sha256:a10f809ab1427854290907316e1b8a76e4e2ab781cbf1138f42cdeb70f4c665c
# drift-engine — multi-stage: build C++ binary, then run Python HTTP server
FROM ${PYTHON_RUNTIME_BASE} AS cpp-builder
RUN apk upgrade --no-cache && apk add --no-cache build-base
WORKDIR /app
COPY drift_engine.cpp .
RUN g++ -O2 -std=c++17 -o drift_engine drift_engine.cpp

# ── Python runtime ──────────────────────────────────────────────────────────
FROM ${PYTHON_RUNTIME_BASE}
RUN apk upgrade --no-cache && apk add --no-cache libstdc++
WORKDIR /app
COPY --from=cpp-builder /app/drift_engine ./drift_engine
COPY server.py requirements.txt ./
RUN python -m pip install --no-cache-dir --only-binary=:all: --upgrade pip "setuptools>=78.1.1" "wheel>=0.46.2" \
    && python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt \
    && python -m pip check

# Build tools are not runtime dependencies. Validate the graph before removing pip itself.
RUN python -m pip uninstall -y setuptools wheel \
    && python -m pip check \
    && python -c 'from importlib.metadata import distributions; from pip._vendor.packaging.requirements import Requirement; from pip._vendor.packaging.utils import canonicalize_name; deps = [Requirement(req) for d in distributions() for req in (d.requires or []) if canonicalize_name(d.metadata["Name"] or "") != "pip"]; assert not any(canonicalize_name(req.name) == "pip" and (req.marker is None or req.marker.evaluate({"extra": ""})) for req in deps), "Runtime dependency on pip"' \
    && python -m pip uninstall -y pip \
    && rm -rf /usr/local/lib/python3.11/ensurepip/_bundled \
    && python -c 'from importlib.metadata import distributions; from importlib.util import find_spec; from pathlib import Path; names = {d.metadata["Name"].lower() for d in distributions() if d.metadata["Name"]}; assert not names.intersection({"pip", "setuptools", "wheel"}); assert all(find_spec(n) is None for n in ("pip", "setuptools", "wheel", "pkg_resources")); assert not Path("/usr/local/lib/python3.11/ensurepip/_bundled").exists(); print("Build-only packaging tools and pip absent")'

RUN addgroup -g 10001 sentinel && adduser -D -H -u 10001 -G sentinel sentinel
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
USER 10001:10001
EXPOSE 7070
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:7070/health')"

CMD ["uvicorn", "server:app", "--no-access-log", "--host", "0.0.0.0", "--port", "7070"]
