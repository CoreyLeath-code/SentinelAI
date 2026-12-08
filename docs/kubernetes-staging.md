# Private Kubernetes core reference (Helm)

The Helm chart under helm/sentinel replaces its historical placeholder ingestion template with three private Deployments and ClusterIP Services for Go ingestion (8080), C++/Python drift (7070) and LLM guard (8000), with release-scoped ingress/egress NetworkPolicies. It is a staging reference, not a verified production installation. The obsolete standalone GPU/backend/frontend manifests have been retired to [historical documentation](reference/retired-kubernetes-manifests.md). The Helm chart is the only supported core Kubernetes deployment path. Existing live legacy resources are not removed by this repository change.

## Prerequisites

- Kubernetes 1.28 or newer with a CNI enforcing NetworkPolicy, DNS labels matching the cluster, and a dedicated namespace with restricted Pod Security admission and tightly controlled pod creation/label permissions.
- Three verified image digests built from compatible source; the chart refuses mutable tags and does not publish images. The synthetic helm/ci-values.yaml is for rendering only.
- An externally managed PostgreSQL instance with migrations 001–013 applied, the separate ingestion, drift and guard roles provisioned, and verified TLS. Use an approved stable database IP (/32 or /128) reachable from pods. Validate the address with the cluster operator; the schema enforces host-only prefix syntax, not address validity or DNS consistency.
- Three distinct existing Kubernetes Secrets with keys bearer-token and database-url. Supply strong unique bearer credentials and role-specific PostgreSQL connection strings using sslmode=verify-full and sslrootcert=/run/warehouse-ca/ca.crt, with the database hostname matching its certificate. A separate existing CA Secret must contain ca.crt. The chart cannot inspect the DSN or attest its TLS settings; verify them before installation. Never commit credentials in values files.
- A private client or TLS gateway and monitoring pods in the same namespace, labeled sentinelai-access=api-client or monitoring. These labels are network selectors, not user identity; both allowed pod groups can reach the full service port. Service bearer authorization is still required for operation routes. Metrics and probes are private but not authenticated by the applications. Keep namespace RBAC strict. No public ingress, external model calls, AWS mirroring, dashboard stack, database, or notification workers are installed by this chart. Use reviewed encrypted transport for API traffic; ClusterIP alone is not TLS.

## Render and review

```bash
helm lint helm/sentinel --strict -f staging-values.yaml
helm template staging helm/sentinel -n sentinel-staging -f staging-values.yaml > rendered.yaml
kubectl apply --dry-run=server -f rendered.yaml -n sentinel-staging
```

Use environment-specific values with real digests, Secret names, DNS selectors and the approved DB address. The default values deliberately cannot be rendered as a deployable stack. Review network policy interactions with the CNI and database NAT; NetworkPolicies are additive and another policy may widen access. Verify default deny and allowed peers with real probes before promotion.

## Staging install and rollback (not executed here)

```bash
helm upgrade --install staging helm/sentinel -n sentinel-staging -f staging-values.yaml --atomic --wait --timeout 10m
kubectl rollout status deployment/staging-ingestion -n sentinel-staging --timeout=300s
kubectl rollout status deployment/staging-drift -n sentinel-staging --timeout=300s
kubectl rollout status deployment/staging-guard -n sentinel-staging --timeout=300s
helm history staging -n sentinel-staging
# After selecting a known compatible prior revision:
helm rollback staging REVISION -n sentinel-staging --wait --timeout 10m
```

The rolling strategy allows one surge pod and zero intentionally unavailable pods. Resource requests/limits, non-root UID/GID 10001, read-only roots, dropped capabilities, RuntimeDefault seccomp, bounded /tmp and disabled service-account token mounting are reference defaults. Ingestion readiness checks the warehouse; drift readiness checks the native engine, not persisted storage; guard readiness is process health only because summaries are advisory. A healthy rollout is not proof of authenticated persistence or dependency health; run the application contracts separately. Helm rollback does not reverse database migrations, so review schema compatibility and backup/restore before upgrades.

The static render CI job performs Helm lint/template, rejects missing values, mutable images, wildcard DB routes and zero replicas, and validates the nine rendered objects. It does not start a Kubernetes cluster, pull the synthetic image references, validate API-server admission, exercise network policy enforcement or execute rollout/rollback. The separate live rollout and network-isolation jobs address these runtime checks.

## Disposable Kubernetes rollout contract

The dedicated CI job builds the real three service images, pushes them to a local disposable registry, and supplies their actual manifest digests to the chart. A fresh kind cluster uses a namespace with restricted Pod Security admission. An external disposable PostgreSQL container is attached to the cluster's Docker network, initialized with the versioned schema and separate roles, then configured with a generated CA and IP-SAN certificate and the reference TLS-only TCP authentication rules. Secrets are generated per run and never stored in the repository. The test uses server-side dry-run, Helm installation, readiness checks and three rounds of authenticated operation tests via local port forwards. It scales ingestion from two to three replicas and changes rolloutToken to force replacement pods, then rolls back to revision 1 and verifies two ready ingestion replicas and the original token. An unchanged rolloutToken does not itself force pod replacement. Change it deliberately when a restart is required, for example after rotating a Secret.

The expected final warehouse evidence is three unique ingestion events, three unique drift events, one correlated incident and three advisory stub summaries. The repeated event submissions must not produce duplicates. This is a single disposable CI environment, not a high-availability or workload benchmark. kind's default CNI does not enforce NetworkPolicy, and port-forward bypasses normal service routing; this test checks admission and operation behavior, not ingress/egress isolation or zero-downtime client traffic. A CNI-enabled staging validation, real gateway TLS and full monitoring/worker integration are still required. No cloud resources or registry publication occur. The job is restricted to a disposable GitHub-hosted runner and cleans up its cluster and database/registry containers.

## Calico network-isolation contract

A second disposable cluster job disables the default kind CNI and installs Calico v3.32.4 from its versioned upstream manifest. The job reuses the real image build, TLS warehouse, restricted namespace, Helm installation and upgrade/rollback sequence. Before upgrading, it checks connections from two allowed same-namespace clients (API and monitoring), an unlabelled same-namespace client and a labelled client in another namespace. The checks cover all three ClusterIP services and all four initial workload pod IPs. Positive controls establish that the permitted targets and an unrelated HTTP listener are reachable before interpreting negative results.

Each actual workload also checks DNS resolution, approved database connectivity or warehouse readiness, and blocked access to the unrelated listener. In-pod commands report the outcome separately from Kubernetes exec failures. Successful validation requires all seven target addresses, fourteen allowed ingress checks, fourteen denied ingress checks and four workload egress checks. [PR #130 CI](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48180872495/job/147883155747) verified all of these checks. The test checks the chosen Calico implementation on a single disposable node; it does not attest EKS, other CNIs, cross-node routing, gateway TLS, unrestricted third-party policy changes, or continuous availability during rollouts. The upstream CNI manifest is version-tagged, not content-digest-pinned. No cloud infrastructure is provisioned.
