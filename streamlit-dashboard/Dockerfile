# Build the one missing wheel from checksum-pinned source in an isolated builder.
ARG ALPINE_PYTHON_BASE=python:3.11-alpine@sha256:a10f809ab1427854290907316e1b8a76e4e2ab781cbf1138f42cdeb70f4c665c
FROM ${ALPINE_PYTHON_BASE} AS watchdog-builder
RUN apk upgrade --no-cache && apk add --no-cache build-base linux-headers \
    && python -m pip install --no-cache-dir --only-binary=:all: "setuptools>=78.1.1" "wheel>=0.46.2"
ADD --checksum=sha256:d7dc3bf0c3417c002ee976e958479c54d8ca18cbb3532fadbe69511fa389da15 https://files.pythonhosted.org/packages/33/d3/38e18c9559b96fca53df98979e72cafcd498aba41b57f0830fc31008ffc2/watchdog-7.1.1.tar.gz /tmp/watchdog-7.1.1.tar.gz
RUN --network=none python -m pip wheel --no-deps --no-build-isolation --no-index \
    --wheel-dir /wheelhouse /tmp/watchdog-7.1.1.tar.gz \
    && cd /wheelhouse && sha256sum watchdog-7.1.1-*.whl > wheel.sha256

FROM ${ALPINE_PYTHON_BASE}
RUN apk upgrade --no-cache
WORKDIR /app
COPY requirements.txt ./
RUN --mount=type=bind,from=watchdog-builder,source=/wheelhouse,target=/wheelhouse,ro \
    python -m pip install --no-cache-dir --only-binary=:all: --upgrade pip "setuptools>=78.1.1" "wheel>=0.46.2" \
    && (cd /wheelhouse && sha256sum -c wheel.sha256) \
    && python -m pip install --no-cache-dir --only-binary=:all: /wheelhouse/watchdog-7.1.1-*.whl -r requirements.txt \
    && python -m pip check \
    && python -m pip uninstall -y setuptools wheel \
    && python -m pip check \
    && python -c 'from importlib.metadata import distributions; from pip._vendor.packaging.requirements import Requirement; from pip._vendor.packaging.utils import canonicalize_name; deps = [Requirement(req) for d in distributions() for req in (d.requires or []) if canonicalize_name(d.metadata["Name"] or "") != "pip"]; assert not any(canonicalize_name(req.name) == "pip" and (req.marker is None or req.marker.evaluate({"extra": ""})) for req in deps)' \
    && python -m pip uninstall -y pip \
    && rm -rf /usr/local/lib/python3.11/ensurepip/_bundled \
    && python -c 'from importlib.metadata import distributions, version; from importlib.util import find_spec; from pathlib import Path; names = {d.metadata["Name"].lower() for d in distributions() if d.metadata["Name"]}; assert not names.intersection({"pip", "setuptools", "wheel"}); assert all(find_spec(n) is None for n in ("pip", "setuptools", "wheel", "pkg_resources")); assert not Path("/usr/local/lib/python3.11/ensurepip/_bundled").exists(); assert version("watchdog") == "7.1.1"'
COPY --from=watchdog-builder /wheelhouse/wheel.sha256 /usr/local/share/watchdog-wheel.sha256
COPY app.py ./
RUN addgroup -g 10001 sentinel && adduser -D -H -u 10001 -G sentinel sentinel
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
USER 10001:10001
EXPOSE 8501
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health')"
CMD ["streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true"]
