ARG PYTHON_RUNTIME_BASE=python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34
FROM ${PYTHON_RUNTIME_BASE}
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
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
COPY app.py .

RUN groupadd --gid 10001 sentinel && useradd --uid 10001 --gid 10001 --no-create-home sentinel
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
USER 10001:10001
EXPOSE 8501
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health')"

CMD ["streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true"]
