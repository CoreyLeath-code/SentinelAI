# Diagnostic candidate only; default service Dockerfiles remain unchanged.
ARG ALPINE_PYTHON_BASE
FROM ${ALPINE_PYTHON_BASE} AS native-builder
WORKDIR /src
COPY . .
RUN if [ -f drift_engine.cpp ]; then \
      apk add --no-cache build-base && \
      g++ -O2 -std=c++17 -o /src/drift_engine drift_engine.cpp; \
    fi

FROM ${ALPINE_PYTHON_BASE}
ARG SERVICE
RUN apk upgrade --no-cache \
    && if [ "$SERVICE" = drift-engine ]; then apk add --no-cache libstdc++; fi
WORKDIR /app
COPY requirements.txt ./
# Do not compile unreviewed Python dependency source distributions as a fallback.
RUN python -m pip install --no-cache-dir --only-binary=:all: --upgrade pip "setuptools>=78.1.1" "wheel>=0.46.2" \
    && python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt \
    && python -m pip check \
    && python -m pip uninstall -y setuptools wheel \
    && python -m pip check \
    && python -c 'from importlib.metadata import distributions; from pip._vendor.packaging.requirements import Requirement; from pip._vendor.packaging.utils import canonicalize_name; deps = [Requirement(req) for d in distributions() for req in (d.requires or []) if canonicalize_name(d.metadata["Name"] or "") != "pip"]; assert not any(canonicalize_name(req.name) == "pip" and (req.marker is None or req.marker.evaluate({"extra": ""})) for req in deps)' \
    && python -m pip uninstall -y pip \
    && rm -rf /usr/local/lib/python3.11/ensurepip/_bundled
COPY --from=native-builder /src/ /app/
RUN addgroup -g 10001 sentinel && adduser -D -H -u 10001 -G sentinel sentinel \
    && if [ "$SERVICE" = drift-engine ]; then test -x /app/drift_engine; fi
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
USER 10001:10001
# Explicit service command is supplied by the diagnostic harness.
