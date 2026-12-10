<p align="center">
  <img width="960" alt="SentinelAI interface" src="https://github.com/user-attachments/assets/33e7a5fb-be0a-495b-a950-7a14b9aedb4b" />
</p>

# SentinelAI — Reproducible Drift-Monitoring Reference System

<!-- portfolio-lifecycle-badges:start -->
[![Latest release](https://img.shields.io/github/v/release/CoreyLeath-code/SentinelAI?display_name=tag&sort=semver)](https://github.com/CoreyLeath-code/SentinelAI/releases/latest)
[![Lifecycle documentation](https://img.shields.io/badge/lifecycle-documented-2563eb)](#ownership-promotion-and-operational-lifecycle)
[![Maintainer](https://img.shields.io/badge/maintainer-Corey%20Leath-111827)](https://github.com/CoreyLeath-code)
<!-- portfolio-lifecycle-badges:end -->

<p align="center">
  <a href="https://github.com/CoreyLeath-code/SentinelAI/actions/workflows/ci-cd.yml"><img alt="CI" src="https://github.com/CoreyLeath-code/SentinelAI/actions/workflows/ci-cd.yml/badge.svg" /></a>
  <a href="https://github.com/CoreyLeath-code/SentinelAI/actions/workflows/aws-telemetry.yml"><img alt="AWS telemetry CI" src="https://github.com/CoreyLeath-code/SentinelAI/actions/workflows/aws-telemetry.yml/badge.svg" /></a>
  <a href="https://github.com/CoreyLeath-code/SentinelAI/actions/workflows/benchmarks.yml"><img alt="Research benchmark" src="https://github.com/CoreyLeath-code/SentinelAI/actions/workflows/benchmarks.yml/badge.svg" /></a>
  <a href="https://github.com/CoreyLeath-code/SentinelAI/actions/workflows/security.yml"><img alt="Security" src="https://github.com/CoreyLeath-code/SentinelAI/actions/workflows/security.yml/badge.svg" /></a>
  <a href="https://github.com/CoreyLeath-code/SentinelAI/actions/workflows/sast.yml"><img alt="SAST" src="https://github.com/CoreyLeath-code/SentinelAI/actions/workflows/sast.yml/badge.svg" /></a>
  <a href="https://github.com/CoreyLeath-code/SentinelAI/actions/workflows/data-validation.yml"><img alt="Schema validation" src="https://github.com/CoreyLeath-code/SentinelAI/actions/workflows/data-validation.yml/badge.svg" /></a>
</p>

<p align="center">
  <a href="docs/aws-firehose-s3.md"><img alt="AWS Data Firehose and S3" src="https://img.shields.io/badge/AWS-Data%20Firehose%20%2B%20S3-FF9900?logo=amazonwebservices&amp;logoColor=white" /></a>
  <a href="benchmarks/benchmark_report.md"><img alt="Python reference p95" src="https://img.shields.io/badge/v1_Python_reference_p95-54.7_%C2%B5s-6f42c1" /></a>
  <a href="benchmarks/benchmark_report.md"><img alt="Synthetic decision F1" src="https://img.shields.io/badge/v1_synthetic_decision_F1-1.000-2ea44f" /></a>
  <a href="LICENSE"><img alt="License MIT" src="https://img.shields.io/badge/License-MIT-yellow.svg" /></a>
</p>

## Reviewer map

| Question | Evidence |
|---|---|
| What drift is measured? | [Formal decision rule](#formal-decision-rule--contract-v2) and [evidence snapshot](#historical-v1-evidence-snapshot) |
| How can I reproduce measurements? | [Benchmark scope](#benchmark-scope-and-reproducibility) and [`benchmarks/`](benchmarks/) |
| How is service behavior tested? | [`tests/`](tests/) and [CI workflows](.github/workflows/) |
| What is optional infrastructure? | [AWS telemetry mirror](#-aws-telemetry-mirror--amazon-data-firehose--s3) and [configuration](#️-configuration) |

**Measurement boundary:** the synthetic Python reference benchmark does not measure native C++ execution, network p95 latency, or real-world drift classification quality.

## Abstract

SentinelAI is a multi-service observability prototype for AI systems. Its directly implemented statistical component compares an expected and an observed histogram with Population Stability Index (PSI) and a Kolmogorov–Smirnov (KS) CDF distance, then raises a drift flag when either configured threshold is crossed.

The Go ingestion service can optionally mirror accepted inference telemetry to Amazon Data Firehose, which Terraform configures to deliver GZIP-compressed NDJSON objects into a private, versioned, encrypted Amazon S3 telemetry bucket. This AWS path is disabled by default for local development and is a best-effort observability mirror, not a transactional dual-write guarantee.

The versioned evidence measures a portable Python reference of the drift decision rule on seeded 32-bin synthetic histograms—not native C++ execution, HTTP latency, concurrent service load, Firehose/S3 throughput, or production drift-detection accuracy. The benchmark is a repeatable regression signal, not a claim of real-world model quality.

## Ingestion API security

The Compose ingestion service defaults to `INGESTION_AUTH_MODE=required`. Generate a unique secret using `openssl rand -hex 32`, set `INGESTION_BEARER_TOKEN` in the private .env file, then pass that same value in the Authorization header when posting to /log. Missing or invalid configuration returns 503; missing or incorrect credentials return 401. Local mode is an explicit opt-in for isolated loopback development with synthetic data only. Never expose local mode to an untrusted network.

The gateway exposes /log, /health and /ready only; Prometheus scrapes ingestion metrics on the internal network and the NGINX exporter uses the unpublished port 8081. The gateway limits /log to 100 requests/sec per directly connected IP with a burst of 200 (429 on excess); an ingress proxy may aggregate client IPs. Ingestion independently limits request bodies to 1 MiB, rejects trailing JSON and enforces server timeouts. TLS termination, dashboard access controls, production network isolation and separate drift/guard credentials are still pending. Rotate the token by replacing it in deployment configuration and restarting the service; clients must update their credential at the same time.

Example (set the shell variable privately to the same token configured for the service):

```bash
curl -X POST http://localhost:8080/log \
  -H "Authorization: Bearer $INGESTION_BEARER_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"model_id":"demo","latency_ms":120}'
```

## Drift and LLM Guard security

Both services default to required bearer authentication. Set independent, randomly generated 32–512 character ASCII tokens in the private .env file: `DRIFT_BEARER_TOKEN` and `GUARD_BEARER_TOKEN`. Use the corresponding Authorization header for POST /drift and POST /summarize. Missing or invalid configuration returns 503; missing, duplicate or incorrect credentials return 401 before request parsing. The explicit `DRIFT_AUTH_MODE=local` and `GUARD_AUTH_MODE=local` settings are development-only for isolated loopback use with synthetic data. Never expose local mode on an untrusted network.

LLM Guard bounds request bodies to 128 KiB, log_data to 16,000 characters, and concurrent summary operations to four per process. It rejects oversized or malformed requests, disallows Ollama HTTP redirects, and uses a rule-based fallback for invalid upstream responses. Summaries are advisory, not trusted instructions; never send secrets or sensitive production logs to an unreviewed model.

Health probes and metrics remain accessible inside the trusted local network (and on explicitly published loopback ports). TLS termination, authenticated dashboard access, production network isolation, model output and privacy review, and distributed rate limits are not established by these service changes. Rotate credentials independently by restarting the relevant service and updating authorized clients. See [service threat model](docs/service-threat-model.md).

## Dashboard security

The Streamlit dashboard now uses an authenticated NGINX gateway on loopback port 8501, with no direct host port for the backend. Configure a bcrypt htpasswd file before access; for nonlocal traffic use the optional TLS overlay and a trusted certificate. Follow the [dashboard security guide](docs/dashboard-security.md) for setup, rotation and limitations. The local Compose network remains trusted; the dashboard uses read-only SQL sessions but a dedicated least-privilege database role is still required for production.

## Application container security

The four reference application images run as UID/GID 10001. Compose drops all Linux capabilities, enables no-new-privileges, uses read-only root filesystems and bounded temporary storage, and sets per-service memory and PID limits. The drift service no longer receives unused database credentials. The dashboard gateway has a separate edge network; the dashboard itself remains connected to the trusted backend network.

The [Container Runtime Security workflow](.github/workflows/container-security.yml) asserts these runtime properties and collects image-specific HIGH/CRITICAL vulnerability inventories and CycloneDX SBOMs. PR scans report individual HIGH/CRITICAL findings; the tag-triggered release workflow now requires the same candidate scan policy in enforcing mode, blocking publication when findings or invalid evidence remain. Python/GCC/Go builder digests and the Trivy scanner digest are pinned from observed CI builds. The Alpine runtime digest is now pinned from observed CI; the updated Go 1.26.10 builder digest is verified and pinned. See [image vulnerability remediation](docs/image-vulnerability-remediation.md) for observed baseline counts, targeted updates and remaining findings. The release currently rebuilds its published ingestion image; exact scanned-image promotion, remaining action pins and broader service isolation remain pending.

## Drift input contract

`POST /drift` accepts equal-length nonnegative finite numeric histograms of 1–4096 bins, with positive finite totals. The HTTP body is capped at 1 MiB; each service process allows four simultaneous native evaluations with a 10-second subprocess timeout. Invalid inputs return 422, oversized bodies return 413, unavailable/busy engines return 503, and native timeouts return 504. `/ready` checks the executable is present and executable; `/health` remains liveness. Run `python drift-engine/test_contract.py -v` after installing `drift-engine/requirements.txt` and `httpx`, with a C++17 compiler available. The versioned statistical formula is described below.

## Formal decision rule — contract v2

Let \(p_i\) and \(q_i\) denote expected and actual weights divided by their respective positive finite totals. For \(B\) bins and \(\epsilon=10^{-6}\), PSI uses smoothed probabilities:

\[
\tilde p_i=\frac{p_i+\epsilon}{1+B\epsilon},\qquad
\tilde q_i=\frac{q_i+\epsilon}{1+B\epsilon}.
\]

\[
\operatorname{PSI}=\sum_{i=1}^{B}(\tilde q_i-\tilde p_i)\log\frac{\tilde q_i}{\tilde p_i},
\qquad
\operatorname{KS}=\max_{1\leq k\leq B}\left|\sum_{i=1}^{k}(p_i-q_i)\right|.
\]

KS uses unsmoothed probabilities. Defaults are PSI > 0.20 or KS > 0.10 (strict comparisons). Set `DRIFT_PSI_THRESHOLD` (finite nonnegative) and `DRIFT_KS_THRESHOLD` (0–1 inclusive) in the drift service environment; invalid configuration rejects computations with HTTP 503. The response reports `contract_version: 2` and both applied thresholds. Compose forwards both settings.

The v2 rule is scale invariant within floating-point tolerance and handles zero bins without dropping their contribution. Time complexity is O(B) and auxiliary working memory is O(1) apart from input vectors. Thresholds are decision settings, not calibrated p-values.

**Migration:** v0.1.x PSI used supplied weights directly and skipped zero bins. Recompute stored baselines and recalibrate thresholds before comparing v2 scores with earlier scores. Version any persisted scores and dashboards by contract. Existing v1 benchmark numbers remain historical; see [benchmark report](benchmarks/benchmark_report.md).

## Historical v1 evidence snapshot

| Measured quantity | Value | What it measures |
|---|---:|---|
| Timed reference evaluations | 20,000 | Seeded, single-process Python decision evaluations after 100 warm-ups |
| Reference latency (median / p95 / p99) | 39.700 / 54.700 / 76.200 µs | Per-decision Python reference latency |
| Reference throughput | 23,031.13 operations/s | Same Python reference workload |
| Peak traced memory | 0.623 MiB | Python allocations reported by tracemalloc |
| Synthetic decision precision / recall / F1 | 1.000 / 1.000 / 1.000 | 2,000 deliberately separated seeded perturbation cases |
| Decision thresholds | PSI > 0.20 or KS > 0.10 | Historical v1 default thresholds |

The full protocol, environment (CPython 3.12.13 on Windows 11), raw confusion matrix, and limitations are versioned in [benchmarks/latest.json](benchmarks/latest.json) and explained in [benchmarks/benchmark_report.md](benchmarks/benchmark_report.md). To reproduce v1, use the v0.1.1 tag in a separate checkout. To generate fresh v2 evidence, run:

```bash
python benchmarks/run_benchmark.py --output benchmarks/contract-v2.json
```

## Research questions

1. Under a leakage-free, labeled production dataset, how well do the fixed PSI/KS thresholds detect meaningful distribution shift?
2. How sensitive are false positives and false negatives to bin count, threshold selection, and zero-bin handling?
3. How does native C++ and end-to-end service latency scale with histogram size and concurrent requests?
4. Which operational metrics best distinguish feature drift from changes in data volume or service latency?

## Production Readiness Guide

> This section is the portfolio audit entry point for **SentinelAI**. It describes an engineering promotion path; it is not a claim that the repository is already production-authorized.

### Architecture flowchart

```mermaid
flowchart LR
    Source --> Build[Release binary] --> Tests[Unit + sanitizer tests] --> Artifact[Versioned artifact]
```

### Quickstart and local validation

The repository uses Python services, a Go ingestion service, and a small C++ drift executable. Reproduce the portable evidence or build the statistical engine directly:

```bash
python benchmarks/run_benchmark.py --output benchmarks/contract-v2.json
g++ -std=c++17 drift-engine/drift_engine.cpp -o drift-engine/drift_engine
```

If the project uses external services, model artifacts, cloud credentials, or private data, start them through documented local fixtures or mocks. Never place secrets or identifiable records in the repository.

### Research-style metrics and benchmarks

| Evidence | Required record |
|---|---|
| Correctness | Test command, commit SHA, runtime, and pass/fail result |
| Performance | Warm-up, sample count, concurrency, median, p95, p99, throughput, and memory |
| Data/model quality | Dataset version, split strategy, leakage controls, calibration, subgroup results, and uncertainty |
| Runtime | Image digest, health-check latency, resource limits, and rollback target |
| Security | Dependency, secret, SAST, container, and SBOM results |

A benchmark number belongs in a versioned artifact tied to a commit and hardware/runtime description. Engineering benchmarks must not be presented as clinical, financial, safety, or model-quality validation without the appropriate domain evidence.

### Extended Q&A

**What is production-ready for this repository?**  
A reproducible build, tested public contract, controlled configuration, observable runtime, documented security boundary, versioned artifacts, and a tested rollback path.

**What must remain explicit?**  
The intended use, excluded use, data/credential handling, model or algorithm limitations, and which metrics are measured versus aspirational.

**What should be completed next?**  
Use the linked production-readiness issue for this repository as the checklist. Resolve missing tests, deployment instructions, observability, supply-chain controls, and release evidence before attaching a production claim.

## 🏛️ Advanced Platform Architecture & Telemetry Decoupling

SentinelAI separates primary inference paths from telemetry and evaluation layers in its local architecture.

```text
[ Incoming User Query ] ───► [ Async Proxy Gateway ] ───► [ Downstream Application ]
                                      │
                         (Non-Blocking Telemetry Mirror)
                                      ▼
                    ┌──────────────────────────────────────┐
                    │    SentinelAI Asynchronous Engine    │
                    ├──────────────────────────────────────┤
                    │  • Parallelized Guardrail Evaluation │
                    │  • LLM SRE Diagnostics               │
                    │  • Token Cost & Allocation Trackers  │
                    └──────────────────┬───────────────────┘
                                       ▼
                         [ Streamlit Observability Control Plane ]
```

## 🚀 Quickstart — Docker Compose (recommended)

> **Prerequisites:** Docker 24+ with Compose v2 (`docker compose version`).

```bash
# 1. Copy environment defaults
cp .env.example .env

# 2. Start the full local stack
docker compose up --build
```

Once running, open:

| Service | URL |
|---------|-----|
| Streamlit Dashboard | http://localhost:8501 |
| Prometheus | http://localhost:9090 |
| Grafana (admin / configured `GF_ADMIN_PASSWORD`) | http://localhost:3000 |
| Ingestion API (NGINX gateway) | http://localhost:8080 |
| Drift Engine API | http://localhost:7070 |
| LLM Guard API | http://localhost:8000 |

### Send a sample inference log

```bash
curl -X POST http://localhost:8080/log \
  -H "Authorization: Bearer $INGESTION_BEARER_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"model_id":"demo","model_version":"v1","latency_ms":120,"tokens_in":32,"tokens_out":64,"status":"ok"}'
```

### Run a drift computation

```bash
curl -X POST http://localhost:7070/drift \
  -H "Authorization: Bearer $DRIFT_BEARER_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"model_id":"demo","feature_name":"latency","expected":[0.2,0.3,0.25,0.25],"actual":[0.1,0.35,0.30,0.25]}'
```

### Summarize an incident (Ollama optional — falls back to rule-based stub)

```bash
curl -X POST http://localhost:8000/summarize \
  -H "Authorization: Bearer $GUARD_BEARER_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"log_data":"PSI 0.35 on latency feature, model demo v1","persist":false}'
```

---

## ⚙️ Configuration

All configuration is via environment variables. Copy `.env.example` to `.env` and adjust.

| Variable | Default | Description |
|----------|---------|-------------|
| `WAREHOUSE_MODE` | `postgres` | `postgres` (local) or `snowflake` |
| `DATABASE_URL` | Postgres DSN | Full Postgres connection string |
| `POSTGRES_USER` | `sentinel` | Postgres user |
| `POSTGRES_PASSWORD` | `sentinel` | Postgres password |
| `POSTGRES_DB` | `sentinel` | Postgres database |
| `FIREHOSE_ENABLED` | `false` | Enables the optional non-blocking Amazon Data Firehose telemetry mirror |
| `FIREHOSE_DELIVERY_STREAM` | `sentinelai-telemetry` | Firehose delivery stream name |
| `FIREHOSE_QUEUE_SIZE` | `1000` | Maximum in-memory records waiting for Firehose delivery |
| `AWS_REGION` | `us-east-1` | AWS region used by the Firehose client |
| `OLLAMA_HOST` | `http://ollama:11434` | Ollama endpoint (optional) |
| `LLM_MODEL` | `llama2` | LLM model name |
| `API_BEARER_TOKEN` | *(unset)* | Required shared bearer token for `POST /infer` and `POST /predict`; both endpoints return 503 until configured |
| `SENTINEL_MODEL_CHECKPOINT` | *(unset)* | Optional filesystem path to a locally trained, reviewed `SentinelModel` state dictionary |
| `SENTINEL_MODEL_SHA256` | *(unset)* | Required hexadecimal SHA-256 digest of that checkpoint; `POST /predict` returns 503 if missing or mismatched |

**Standalone inference dashboard:** `dashboard/app.py` (separate from the Compose `streamlit-dashboard` service) sends requests only to `http://127.0.0.1:8000/infer`. Run the GPU inference API and this dashboard on the same trusted host, configure the same `API_BEARER_TOKEN` in both processes, and keep the dashboard bound to loopback (for example, `streamlit run dashboard/app.py --server.address 127.0.0.1`). Do not expose the dashboard publicly without separate user authentication and authorization. Arbitrary destinations, redirects, and environment-configured HTTP proxies are intentionally disabled.

**GPU inference trust boundary:** `POST /predict` never fabricates model outputs from newly initialized weights. Train a compatible 16-feature `SentinelModel` separately, save its state dictionary from trusted code, compute its SHA-256 digest and mount the reviewed artifact read-only. Both variables must be configured before predictions are enabled; the repo does not include a trained checkpoint or independently validated prediction-quality metrics.

**Snowflake (optional):** set `WAREHOUSE_MODE=snowflake` and fill in `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER`, `SNOWFLAKE_PASSWORD`, `SNOWFLAKE_DATABASE`, `SNOWFLAKE_SCHEMA`, `SNOWFLAKE_WAREHOUSE`.

---

## Load-balanced ingestion path

The host-facing ingestion endpoint is an NGINX gateway at port `8080`; Go ingestion replicas are internal-only and can be started with `docker compose up --build --scale ingestion-service=3`. `/health` is liveness and `/ready` includes the Postgres dependency; the CI smoke test checks gateway readiness, multi-replica routing, and continued readiness after one replica stops. The optional `EXPOSE_INSTANCE_ID=true` setting exists only for that test and is disabled by default.

When `FIREHOSE_ENABLED=true`, a bounded worker mirrors accepted inference events to Amazon Data Firehose after the primary warehouse path succeeds. Firehose queue pressure or AWS delivery errors do not change `/ready` and do not fail an otherwise accepted primary ingestion request; they are surfaced through Prometheus metrics and logs.

## 🏗️ Architecture

```text
User → NGINX Ingestion Gateway (8080) → Go Ingestion Replicas → Postgres (local) / Snowflake (optional)
                                        │
                                        ├──► bounded Firehose queue ──► Amazon Data Firehose ──► Amazon S3
                                        │                                  │
                                        │                                  └──► CloudWatch delivery logs
                                        ↓
                              Drift Engine C++ (7070)
                                        ↓
                               LLM Guard Python (8000)
                                        ↓
                           Streamlit Dashboard (8501)
                                        ↓
                         Prometheus (9090) + Grafana (3000)
```

### Services

| Service | Language | Port | Description |
|---------|----------|------|-------------|
| `ingestion-service` | Go | 8080 | Receives inference logs, writes to warehouse, optionally mirrors to Firehose |
| `drift-engine` | C++ + Python | 7070 | PSI/KS drift detection |
| `llm-guard` | Python | 8000 | LLM-powered incident summarization |
| `streamlit-dashboard` | Python | 8501 | Control plane UI |
| `postgres` | — | 5432 | Local warehouse (default) |
| `prometheus` | — | 9090 | Metrics scraping |
| `grafana` | — | 3000 | Dashboards |
| Amazon Data Firehose | AWS managed | — | Optional telemetry buffering and delivery |
| Amazon S3 | AWS managed | — | Optional compressed telemetry lake |

---

## ☁️ AWS telemetry mirror — Amazon Data Firehose + S3

The `terraform/` configuration defines an AWS telemetry path that can be provisioned independently of local Docker Compose:

```mermaid
flowchart LR
    App[Model / application] --> Gateway[NGINX]
    Gateway --> Go[Go ingestion replicas]
    Go --> Warehouse[(Postgres / Snowflake path)]
    Go -. bounded fail-open mirror .-> Queue[In-memory queue]
    Queue --> Firehose[Amazon Data Firehose]
    Firehose --> S3[(Private S3 telemetry bucket)]
    Firehose --> CW[CloudWatch delivery logs]
```

Terraform defines a private S3 bucket with public-access blocking, versioning, SSE-S3 encryption and a configurable retention policy; a Firehose stream with 60-second / 5-MiB buffering, GZIP compression and time-partitioned S3 prefixes; CloudWatch delivery logging; a Firehose service role; and a separate least-privilege writer policy for the SentinelAI workload.

```bash
cd terraform
terraform init
terraform fmt -check
terraform validate
terraform plan
```

Do not commit AWS access keys. The Go producer uses the AWS SDK default credential chain; for an EKS deployment, attach the Terraform `firehose_writer_policy_arn` output to the ingestion workload identity rather than injecting long-lived credentials.

Producer-side observability is exposed through:

```text
ingestion_firehose_records_total{status="queued"}
ingestion_firehose_records_total{status="delivered"}
ingestion_firehose_records_total{status="error"}
ingestion_firehose_records_total{status="dropped"}
```

### AWS validation boundary

The repository CI validates the AWS integration code without requiring AWS credentials:

- `go mod tidy` must produce no module-file drift.
- `go test ./...` validates Firehose configuration and NDJSON `PutRecord` behavior against a fake client.
- `terraform fmt`, `terraform init -backend=false`, and `terraform validate` verify the IaC syntax and provider graph.
- The normal Docker Compose CI continues to exercise the local multi-replica ingestion path with Firehose disabled by default.

CI does **not** run `terraform apply`, create billable AWS resources, or prove live Firehose-to-S3 delivery. Live AWS throughput, durability, retry behavior, IAM attachment, and end-to-end delivery latency remain deployment-level validation work.

This path is implemented as a best-effort telemetry mirror. The queue is bounded and in-memory, process termination can lose queued mirror records, and SDK retries may create duplicates. See [docs/aws-firehose-s3.md](docs/aws-firehose-s3.md) for deployment, IAM, failure semantics, observability, and cost controls.

---

## 📊 Research Metrics & Benchmarks

The committed baseline below is historical v1 evidence. The current seeded harness implements v2; current measurements are produced as CI artifacts and must not be equated with v1. These numbers measure the Python reference implementation—not native C++ or end-to-end HTTP latency. See the [full methodology, interpretation, and limitations](benchmarks/benchmark_report.md) and [raw JSON evidence](benchmarks/latest.json).

### Historical v1 reproducible baseline

| Metric | Value | Protocol | Source |
|---|---:|---|---|
| Timed evaluations | 20,000 | 100 warm-ups, 32 bins, seed `20260718` | `v0.1.1:benchmarks/run_benchmark.py` → `benchmarks/latest.json` |
| Mean latency | 41.706 µs | Per-decision reference latency | `v0.1.1:benchmarks/run_benchmark.py` → `benchmarks/latest.json` |
| Median latency | 39.700 µs | Per-decision reference latency | `v0.1.1:benchmarks/run_benchmark.py` → `benchmarks/latest.json` |
| P95 / P99 latency | 54.700 / 76.200 µs | Linear percentile interpolation | `v0.1.1:benchmarks/run_benchmark.py` → `benchmarks/latest.json` |
| Minimum / maximum | 23.700 / 319.200 µs | Observed range | `v0.1.1:benchmarks/run_benchmark.py` → `benchmarks/latest.json` |
| Throughput | 23,031.13 operations/s | Single-process CPython reference | `v0.1.1:benchmarks/run_benchmark.py` → `benchmarks/latest.json` |
| Peak traced memory | 0.623 MiB | Python `tracemalloc` | `v0.1.1:benchmarks/run_benchmark.py` → `benchmarks/latest.json` |
| Precision / recall / F1 | 1.000 / 1.000 / 1.000 | 2,000 balanced synthetic cases | `v0.1.1:benchmarks/run_benchmark.py` → `benchmarks/latest.json` |
| Confusion matrix | TP 1000 · TN 1000 · FP 0 · FN 0 | Controlled seeded classes | `v0.1.1:benchmarks/run_benchmark.py` → `benchmarks/latest.json` |
| Environment | CPython 3.12.13 · Windows 11 | Recorded 2026-07-18 | `v0.1.1:benchmarks/run_benchmark.py` → `benchmarks/latest.json` |

### Benchmark scope and reproducibility

```bash
python benchmarks/run_benchmark.py --output benchmarks/contract-v2.json
```

CI reruns the v2 benchmark on every pull request, validates the contract version, commit SHA, schema and F1 regression floor, and uploads raw evidence for 30 days. For comparable hosts, median or P95 increases above 15% require investigation and a documented baseline update.

The historical v1 perfect synthetic classification result is a regression signal for deliberately separated perturbation classes; it is **not** a production accuracy claim. Native C++, service concurrency, network, warehouse, GPU, Firehose/S3 throughput, and real-world labeled drift benchmarks remain future evaluation layers.

### Test and evidence status

| Evidence | Current repository contract | Source |
|---|---|---|
| Drift benchmark raw data | Versioned JSON | `benchmarks/latest.json` |
| Drift benchmark methodology | Versioned report | `benchmarks/benchmark_report.md` |
| Firehose producer validation | Unit-tested configuration + serialized `PutRecord` payloads | `ingestion-service/firehose_test.go` |
| AWS IaC validation | Formatting, provider initialization without backend, Terraform validation | `.github/workflows/aws-telemetry.yml` |
| Local ingestion resilience | Multi-replica NGINX routing and one-replica-loss readiness smoke test | `.github/workflows/ci-cd.yml` |

### Observability metrics

| Metric | Type | Emitted by | Purpose |
|---|---|---|---|
| `ingestion_logs_total{status}` | Counter | `ingestion-service/main.go` | Primary ingestion outcomes |
| `ingestion_handler_seconds` | Histogram | `ingestion-service/main.go` | Ingestion handler latency |
| `ingestion_firehose_records_total{status}` | Counter | `ingestion-service/firehose.go` | Firehose queued, delivered, error, and dropped records |
| `drift_detected_total` | Counter | `drift-engine/server.py` | Drift event count |
| `drift_compute_seconds` | Histogram | `drift-engine/server.py` | Drift calculation latency |
| `llm_guard_summaries_total{method}` | Counter | `llm-guard/app.py` | Ollama vs fallback summary count |
| `llm_guard_summary_seconds` | Histogram | `llm-guard/app.py` | Summary generation latency |

---

## Production-readiness roadmap — v0.2.0

Track implementation, acceptance criteria and release evidence in [PRODUCTION_ROADMAP.md](PRODUCTION_ROADMAP.md). The target is a hardened reference deployment, not an assertion of a running production service.

| Phase | Priority | Status |
|---|---|---|
| 1. Drift engine correctness and API contract | P0 | Complete (CI verified) |
| 2. Secure service boundaries and supply chain | P0 | Complete (reference CI) |
| 3. Ingestion, persistence and resilience | P0 | Complete (reference CI) |
| 4. Operational monitoring and incident management | P1 | Complete (reference CI) |
| 5. Deployment and recovery | P1 | Complete (reference scope; live cloud certification deferred) |
| 6. Performance and quality evidence | P1 | Complete (scoped reference CI) |
| 7. Release validation and publication | P0 release gate | Pending exact-source publication and verification |

**Current priority:** v0.2.0 reference release validation and publication. The reference application images reported zero HIGH/CRITICAL findings in the latest verified main scans; Phase 6 historical scoped evidence includes 180,000 events persisted in 30 minutes and 82.83% combined Go statement coverage. Actual AWS/EKS and Snowflake certification is separately deferred and unverified, not implied by this release. See the roadmap for linked evidence.

---

## Ownership, promotion, and operational lifecycle

**Accountable owner:** [Corey Leath](https://github.com/CoreyLeath-code) maintains this portfolio repository. Contributions and operational changes should be traceable through GitHub issues, pull requests, review, and a versioned release record.

**Evidence boundary:** this repository documents a reproducible engineering project. It must not be interpreted as a claim of a continuously operated production service, live customer deployment, or managed staging environment unless that evidence is explicitly linked here.

| Lifecycle stage | Ownership and control | Promotion evidence |
|---|---|---|
| **Develop** | The change owner works in an isolated branch or local environment, uses example configuration rather than secrets, and updates tests and documentation with the code. | Local validation plus the repository's automated checks where configured. |
| **Stage** | The maintainer validates the deployable artifact and environment-specific configuration before a production promotion. | No always-on hosted staging environment is asserted by this README; staging must use non-production credentials/data and record validation results. |
| **Produce** | The maintainer approves a versioned release only after required checks, security review, and rollback expectations have been evaluated. | A Git tag, release notes, immutable artifact or image digest where applicable, and a documented rollback target. |
| **Monitor** | The maintainer owns service health, error, latency, data/model-quality, and security signals appropriate to the project. | Logs, metrics, dashboards, alerts, and an incident record where an operational deployment exists. |

### Operating expectations

- Treat configuration, credentials, datasets, model artifacts, and infrastructure state as environment-specific; do not commit secrets or production data.
- Block promotion when automated validation, dependency/security checks, or release evidence is incomplete.
- Record material incidents, remediation, and follow-up work in GitHub so ownership survives handoffs.
- Reassess this lifecycle when the project gains a real hosted environment, service-level objective, on-call rotation, or regulated-use case.

*Lifecycle statement added during the portfolio L6 audit on 2026-11-11.*

### Least-privilege local warehouse

Use the optional [database role overlay](docs/database-roles.md) to provision independent ingestion, LLM Guard and read-only dashboard credentials. The base Compose configuration remains compatible with the existing shared DSN; production database TLS and secret management are separate requirements.

### API HTTPS ingress

The optional [API TLS overlay](docs/api-tls.md) provides certificate-verified HTTPS for ingestion, drift and LLM Guard with required bearer credentials and restricted public routes. Use the separate dashboard TLS and database roles overlays for their respective controls. Internal service traffic remains on the trusted local network.

### Encrypted PostgreSQL transport

Combine the least-privilege warehouse overlay with the optional [PostgreSQL TLS overlay](docs/postgres-tls.md) for certificate-verified database connections, SCRAM authentication and no published warehouse port.

### Segmented secure reference deployment

Apply the [network segmentation overlay](docs/network-segmentation.md) after the database roles and TLS overlays to separate warehouse connections, application planes and private monitoring. This isolated profile disables external Firehose delivery; production egress requires separate review.

### LLM Guard privacy

The Guard sends only allowlisted coarse incident signals to Ollama instead of raw telemetry. See [Guard privacy and advisory summaries](docs/guard-privacy.md) for bounded response behavior, output filtering and limitations.

### Ingestion durability contract

See [ingestion durability](docs/ingestion-durability.md): POST /log acknowledges only successful PostgreSQL inserts, rejects invalid telemetry, and returns 503 when storage is unavailable. Snowflake ingestion is unsupported pending a real persistent integration.

### Idempotent telemetry ingestion

Clients may provide a stable `event_id` with each telemetry request. Identical retries return the same ID without duplicate primary inserts; changed payloads with the same ID return HTTP 409. See [event identity and migration](docs/event-identity.md) before upgrading an existing PostgreSQL volume.

### Graceful ingestion shutdown

See [shutdown and bounded mirror queues](docs/ingestion-shutdown.md) for HTTP draining, termination budgets, and best-effort Firehose behavior.

### Durable Firehose outbox

The optional transactional [outbox capture mode](docs/firehose-outbox.md) persists pending mirror records together with primary events. A separately configured delivery worker supports leased batch delivery, partial failure recovery and automatic retries; keep capture disabled in live deployments pending release gates.

### Dead-letter recovery

Durable delivery quarantines unconfirmed events after ten claimed attempts. A separately authorized operator may replay a specific event ID; dead letters remain subject to the shared bounded outbox budget. See [operator recovery procedure](docs/firehose-outbox.md).

### Recovery audit and retention

Migration 006 retains metadata-only recovery history after outbox settlement. Explicit operator-confirmed discard is age-gated, and optional owner-only audit pruning is bounded. See [retention and recovery history](docs/firehose-outbox.md#retention-and-recovery-history). No automatic payload deletion is enabled.

### Outbox observability

The reference Prometheus deployment monitors aggregate outbox capacity, dead letters, retries, lease expiry and ledger consistency when durable capture is enabled. See [outbox monitoring and response](docs/outbox-monitoring.md).

### Integrated resilience drill

The dedicated reference CI job exercises authenticated writes, abrupt replica loss, warehouse outage/recovery and fake Firehose batch retry using real persisted events. See [acceptance contract and limits](docs/ingestion-resilience-drill.md).

### Versioned drift persistence (opt-in)

The drift API can persist immutable model/version/feature baseline versions and idempotent window scores when configured with the dedicated drift database role. Stateless requests remain supported. See [versioned drift persistence](docs/versioned-drift.md). Phase 3 passed the integrated reference CI acceptance drill; this is not production certification.

### Automated drift incidents

Persisted detected drift creates or updates an unresolved incident for the model/version/feature/baseline/bin schema. See [incident correlation and severity policy](docs/drift-incidents.md). Operator lifecycle and notifications remain separate work.

### Incident lifecycle

Authorized database operators can acknowledge and resolve persisted drift incidents with stale-review protection and transactional lifecycle auditing. See [incident lifecycle runbook](docs/incident-lifecycle.md).

### Local alert notification delivery

The optional Alertmanager overlay forwards grouped Prometheus firing and resolved alerts to a private bounded webhook receiver. See [local alert delivery](docs/alert-delivery.md). External paging and per-incident notifications remain separate tasks.

### Durable incident notifications

New incident lifecycle events enqueue transactional notification intents, delivered by a leased worker to an authenticated local durable receipt endpoint. See [incident notification reference setup](docs/incident-notifications.md).

### Service health monitoring

Reference Prometheus profiles evaluate service scrape health, gateway and warehouse readiness, operation error ratios, p95 latency and drift detection. See [service monitoring and triage](docs/service-monitoring.md).

### Service reliability objectives

Reference Prometheus recording rules track observed rolling availability and latency, error-budget remaining and multi-window availability burn alerts. See [service SLOs and error budgets](docs/service-slos.md) for targets, coverage limitations and triage.

### Structured request correlation

Operation responses include a server-generated `X-Request-ID` that correlates privacy-conscious application and reference gateway JSON records. See [request correlation and operator workflow](docs/request-correlation.md).

### Grafana reliability dashboard

The provisioned **SentinelAI — Reliability & Operations** dashboard visualizes SLOs, error budgets, burn rates, core service health and shared delivery queues. See [reliability dashboard guide](docs/reliability-dashboard.md).

### Operational incident recovery drill

CI exercises native HTTP drift detection, durable lifecycle notifications, restricted operator review and recovery from a real disposable PostgreSQL outage. See [operational incident drill](docs/operational-incident-drill.md).

### Private Kubernetes staging reference

The Helm chart renders private ingestion, drift and guard workloads with immutable image references, restricted pod security and explicit database network access. See [Kubernetes staging guide](docs/kubernetes-staging.md) before deploying. Historical standalone manifests have been retired from k8s/ and preserved in [non-deployable documentation](docs/reference/retired-kubernetes-manifests.md).

### Warehouse disaster recovery

See [PostgreSQL logical backup and recovery](docs/postgres-recovery.md) for checksum-verified archives, isolated restores, role reprovisioning and recovery acceptance. Never run a restore over an existing warehouse.

For new managed warehouses, see [versioned PostgreSQL migrations](docs/postgres-migrations.md) for checksum tracking, atomic upgrades and verification. Existing untracked warehouses require explicit reconciliation.
