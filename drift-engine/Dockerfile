ARG PYTHON_RUNTIME_BASE=python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34
# drift-engine — multi-stage: build C++ binary, then run Python HTTP server
FROM gcc:12@sha256:f5f15b28d5621396c6b42f7266a61edb60669d19c801b72cc8e0cc2dc0b7dfa8 AS cpp-builder
WORKDIR /app
COPY drift_engine.cpp .
RUN g++ -O2 -std=c++17 -o drift_engine drift_engine.cpp

# ── Python runtime ──────────────────────────────────────────────────────────
FROM ${PYTHON_RUNTIME_BASE}
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --from=cpp-builder /app/drift_engine ./drift_engine
COPY server.py requirements.txt ./
RUN python -m pip install --no-cache-dir --upgrade pip "setuptools>=78.1.1" "wheel>=0.46.2" \
    && python -m pip install --no-cache-dir -r requirements.txt \
    && python -m pip check

# Build tools are not runtime dependencies. Validate the graph before removing pip itself.
RUN python -m pip uninstall -y setuptools wheel \
    && python -m pip check \
    && python -c 'from importlib.metadata import distributions; from pip._vendor.packaging.requirements import Requirement; from pip._vendor.packaging.utils import canonicalize_name; deps = [Requirement(req) for d in distributions() for req in (d.requires or []) if canonicalize_name(d.metadata["Name"] or "") != "pip"]; assert not any(canonicalize_name(req.name) == "pip" and (req.marker is None or req.marker.evaluate({"extra": ""})) for req in deps), "Runtime dependency on pip"' \
    && python -m pip uninstall -y pip \
    && rm -rf /usr/local/lib/python3.11/ensurepip/_bundled \
    && python -c 'from importlib.metadata import distributions; from importlib.util import find_spec; from pathlib import Path; names = {d.metadata["Name"].lower() for d in distributions() if d.metadata["Name"]}; assert not names.intersection({"pip", "setuptools", "wheel"}); assert all(find_spec(n) is None for n in ("pip", "setuptools", "wheel", "pkg_resources")); assert not Path("/usr/local/lib/python3.11/ensurepip/_bundled").exists(); print("Build-only packaging tools and pip absent")'

RUN groupadd --gid 10001 sentinel && useradd --uid 10001 --gid 10001 --no-create-home sentinel
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
USER 10001:10001
EXPOSE 7070
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:7070/health')"

CMD ["uvicorn", "server:app", "--no-access-log", "--host", "0.0.0.0", "--port", "7070"]
