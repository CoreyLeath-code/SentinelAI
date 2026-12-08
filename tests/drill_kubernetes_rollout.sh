#!/usr/bin/env bash
# Disposable GitHub-hosted runner only. No cloud resources or shared clusters.
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
test "${RUNNER_ENVIRONMENT:-}" = github-hosted
for tool in kind kubectl helm docker openssl curl python3; do command -v "$tool"; done
cluster=sentinel-rollout-ci
registry=sentinel-rollout-registry
database=sentinel-rollout-postgres
namespace=sentinel-staging
release=staging
work="$(mktemp -d)"
export KUBECONFIG="$work/kubeconfig"
cleanup() {
  local rc=$?
  trap - EXIT
  if (( rc != 0 )); then echo "Rollout drill failed (exit $rc)" >&2; fi
  if (( rc != 0 )); then
    kubectl -n "$namespace" get pods,deploy,events -o wide || true
    kubectl -n "$namespace" logs -l app.kubernetes.io/name=sentinel --all-containers --tail=40 || true
  fi
  kind delete cluster --name "$cluster" || true
  docker rm -fv "$database" "$registry" >/dev/null 2>&1 || true
  rm -rf "$work"
  exit "$rc"
}
# Refuse to operate on existing names before enabling cleanup.
test -z "$(docker ps -aq --filter "name=^/${registry}$" --filter "name=^/${database}$")"
if kind get clusters | grep -Fxq "$cluster"; then exit 1; fi
trap cleanup EXIT
docker run -d --name "$registry" -p 127.0.0.1:5000:5000 registry:2 >/dev/null
if [[ "${SENTINEL_POLICY_DRILL:-false}" = true ]]; then
  cat > "$work/kind.yaml" <<'YAML'
kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
networking:
  disableDefaultCNI: true
  podSubnet: 192.168.0.0/16
YAML
  kind create cluster --name "$cluster" --kubeconfig "$KUBECONFIG" --config "$work/kind.yaml" --wait 0s
  curl --fail --silent --show-error --location --max-time 90 \
    https://raw.githubusercontent.com/projectcalico/calico/v3.32.4/manifests/calico.yaml -o "$work/calico.yaml"
  kubectl apply -f "$work/calico.yaml"
  kubectl -n kube-system rollout status daemonset/calico-node --timeout=300s
  kubectl -n kube-system rollout status deployment/calico-kube-controllers --timeout=300s
  kubectl wait --for=condition=Ready nodes --all --timeout=300s
  kubectl -n kube-system rollout status deployment/coredns --timeout=180s
else
  kind create cluster --name "$cluster" --kubeconfig "$KUBECONFIG" --wait 120s
fi
docker network connect kind "$registry"
# Map node-local registry hostname to the private registry container.
for node in $(kind get nodes --name "$cluster"); do
  docker exec "$node" mkdir -p /etc/containerd/certs.d/localhost:5000
  printf '[host."http://%s:5000"]\n' "$registry" |
    docker exec -i "$node" tee /etc/containerd/certs.d/localhost:5000/hosts.toml >/dev/null
done
kubectl create namespace "$namespace"
kubectl label namespace "$namespace" pod-security.kubernetes.io/enforce=restricted pod-security.kubernetes.io/enforce-version=latest

# Build the actual source images and push manifests to the local registry.
# No external registry credentials or publication.
for pair in ingestion:ingestion-service drift:drift-engine guard:llm-guard; do
  component="${pair%%:*}"
  context="${pair#*:}"
  tag="localhost:5000/sentinel-$component:ci"
  docker build --tag "$tag" "$context"
  docker push "$tag"
  digest="$(docker image inspect "$tag" --format '{{index .RepoDigests 0}}')"
  [[ "$digest" =~ ^localhost:5000/sentinel-$component@sha256:[0-9a-f]{64}$ ]]
  printf '%s\n' "$digest" > "$work/$component.image"
done

# External-to-cluster disposable warehouse, no published host port.
admin_pw="$(openssl rand -hex 24)"
export INGESTION_DB_PASSWORD="$(openssl rand -hex 24)"
export GUARD_DB_PASSWORD="$(openssl rand -hex 24)"
export DASHBOARD_DB_PASSWORD="$(openssl rand -hex 24)"
export DRIFT_DB_PASSWORD="$(openssl rand -hex 24)"
docker run -d --name "$database" --network kind \
  -e POSTGRES_USER=sentinel -e POSTGRES_DB=sentinel -e POSTGRES_PASSWORD="$admin_pw" \
  -v "$PWD/docker/initdb:/docker-entrypoint-initdb.d:ro" postgres:16-alpine >/dev/null
for attempt in $(seq 1 60); do
  if docker exec "$database" pg_isready -h 127.0.0.1 -U sentinel -d sentinel >/dev/null; then break; fi
  sleep 2
done
docker exec "$database" pg_isready -h 127.0.0.1 -U sentinel -d sentinel
docker exec -i -e INGESTION_DB_PASSWORD -e GUARD_DB_PASSWORD -e DASHBOARD_DB_PASSWORD "$database" \
  psql -X -U sentinel -d sentinel -v ON_ERROR_STOP=1 < docker/roles/roles.sql
docker exec -i -e DRIFT_DB_PASSWORD "$database" psql -X -U sentinel -d sentinel -v ON_ERROR_STOP=1 < docker/roles/drift.sql
db_ip="$(docker inspect "$database" --format '{{(index .NetworkSettings.Networks "kind").IPAddress}}')"
test -n "$db_ip"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=Sentinel-CI-CA \
  -addext basicConstraints=critical,CA:TRUE -keyout "$work/ca.key" -out "$work/ca.crt"
openssl req -new -newkey rsa:2048 -nodes -subj /CN=Sentinel-CI-DB -keyout "$work/server.key" -out "$work/server.csr"
printf 'subjectAltName=IP:%s\nextendedKeyUsage=serverAuth\n' "$db_ip" > "$work/server.ext"
openssl x509 -req -in "$work/server.csr" -CA "$work/ca.crt" -CAkey "$work/ca.key" -CAcreateserial \
  -days 1 -extfile "$work/server.ext" -out "$work/server.crt"
docker cp "$work/server.key" "$database:/var/lib/postgresql/data/server.key"
docker cp "$work/server.crt" "$database:/var/lib/postgresql/data/server.crt"
docker cp docker/postgres-tls/pg_hba.conf "$database:/var/lib/postgresql/data/pg_hba.conf"
docker exec "$database" sh -c 'chown postgres:postgres "$PGDATA/server.key" "$PGDATA/server.crt" "$PGDATA/pg_hba.conf"; chmod 600 "$PGDATA/server.key"'
docker exec "$database" psql -X -U sentinel -d sentinel -v ON_ERROR_STOP=1 -c "ALTER SYSTEM SET ssl=on"
docker exec "$database" psql -X -U sentinel -d sentinel -v ON_ERROR_STOP=1 -c "ALTER SYSTEM SET ssl_min_protocol_version='TLSv1.2'"
docker restart "$database" >/dev/null
for attempt in $(seq 1 30); do
  if docker exec "$database" pg_isready -h 127.0.0.1 -U sentinel -d sentinel >/dev/null; then break; fi
  sleep 2
done
docker exec "$database" pg_isready -h 127.0.0.1 -U sentinel -d sentinel
kubectl -n "$namespace" create secret generic staging-warehouse-ca --from-file=ca.crt="$work/ca.crt"
for component in ingestion drift guard; do
  case "$component" in
    ingestion) pw="$INGESTION_DB_PASSWORD"; role=sentinel_ingestion ;;
    drift) pw="$DRIFT_DB_PASSWORD"; role=sentinel_drift ;;
    guard) pw="$GUARD_DB_PASSWORD"; role=sentinel_guard ;;
  esac
  token="$(openssl rand -hex 32)"
  printf '%s' "$token" > "$work/$component.token"
  printf 'postgresql://%s:%s@%s:5432/sentinel?sslmode=verify-full&sslrootcert=/run/warehouse-ca/ca.crt' "$role" "$pw" "$db_ip" > "$work/$component.dsn"
  kubectl -n "$namespace" create secret generic "staging-$component" \
    --from-file=bearer-token="$work/$component.token" --from-file=database-url="$work/$component.dsn"
done
cat > "$work/values.yaml" <<EOF
warehouse:
  cidr: $db_ip/32
  caSecret: staging-warehouse-ca
services:
  ingestion:
    image: $(cat "$work/ingestion.image")
    secret: staging-ingestion
  drift:
    image: $(cat "$work/drift.image")
    secret: staging-drift
  guard:
    image: $(cat "$work/guard.image")
    secret: staging-guard
EOF
helm template "$release" helm/sentinel -n "$namespace" -f "$work/values.yaml" > "$work/rendered.yaml"
kubectl -n "$namespace" apply --dry-run=server -f "$work/rendered.yaml" >/dev/null
helm upgrade --install "$release" helm/sentinel -n "$namespace" -f "$work/values.yaml" --atomic --wait --timeout 5m

rollout() {
  for component in ingestion drift guard; do
    kubectl -n "$namespace" rollout status "deployment/staging-$component" --timeout=180s
  done
}
rollout

# Read exact annotation keys from JSON rather than escaped JSONPath.
verify_revision() {
  local expected_token="$1" expected_ingestion="$2"
  local component expected_count
  for component in ingestion drift guard; do
    expected_count=1
    if [[ "$component" = ingestion ]]; then expected_count="$expected_ingestion"; fi
    kubectl -n "$namespace" get deployment "staging-$component" -o json > "$work/$component.deployment.json"
    python3 - "$work/$component.deployment.json" "$expected_token" "$expected_count" <<'PY'
import json
import sys
from pathlib import Path

deployment = json.loads(Path(sys.argv[1]).read_text())
expected_token, expected_count = sys.argv[2], int(sys.argv[3])
spec, status = deployment["spec"], deployment["status"]
token = spec["template"]["metadata"].get("annotations", {}).get("sentinelai.io/rollout-token")
name = deployment["metadata"]["name"]
actual = {
    "token": token, "desired": spec["replicas"],
    "updated": status.get("updatedReplicas", 0),
    "ready": status.get("readyReplicas", 0),
    "available": status.get("availableReplicas", 0),
    "observed_generation": status.get("observedGeneration"),
}
print(name, json.dumps(actual), flush=True)
assert token == expected_token, (name, "rollout token", token, expected_token)
assert status.get("observedGeneration") == deployment["metadata"]["generation"], (name, "stale generation")
assert all(actual[key] == expected_count for key in ("desired", "updated", "ready", "available")), (name, actual, expected_count)
PY
  done
}
verify_revision initial 2

# Use port-forward only within the ephemeral runner, not a public ingress.
smoke() {
  local phase="$1"
  kubectl -n "$namespace" port-forward --address 127.0.0.1 svc/staging-ingestion 18080:8080 > "$work/ingestion.forward" 2>&1 &
  local p1=$!
  kubectl -n "$namespace" port-forward --address 127.0.0.1 svc/staging-drift 17070:7070 > "$work/drift.forward" 2>&1 &
  local p2=$!
  kubectl -n "$namespace" port-forward --address 127.0.0.1 svc/staging-guard 18000:8000 > "$work/guard.forward" 2>&1 &
  local p3=$!
  local rc=0
  python3 tests/verify_kubernetes_smoke.py "$work" "$phase" || rc=$?
  kill "$p1" "$p2" "$p3" 2>/dev/null || true
  wait "$p1" "$p2" "$p3" 2>/dev/null || true
  return "$rc"
}
smoke initial
if [[ "${SENTINEL_POLICY_DRILL:-false}" = true ]]; then
  python3 tests/verify_kubernetes_isolation.py "$work" "$namespace" "$db_ip"
fi
helm upgrade "$release" helm/sentinel -n "$namespace" -f "$work/values.yaml" --set services.ingestion.replicas=3 --set rolloutToken=upgraded --atomic --wait --timeout 5m
rollout
verify_revision upgraded 3
smoke upgraded
helm rollback "$release" 1 -n "$namespace" --wait --timeout 5m
rollout
verify_revision initial 2
smoke rolled-back
# Each stage must persist one unique event; retries must not duplicate writes.
test "$(docker exec "$database" psql -X -U sentinel -d sentinel -Atc "SELECT count(*) FROM public.inference_logs WHERE event_id LIKE 'kube-ci-%'")" = 3
test "$(docker exec "$database" psql -X -U sentinel -d sentinel -Atc "SELECT count(*) FROM public.drift_scores WHERE event_id LIKE 'kube-ci-%'")" = 3
test "$(docker exec "$database" psql -X -U sentinel -d sentinel -Atc "SELECT count(*) FROM public.incidents WHERE model_id='kube-ci'")" = 1
test "$(docker exec "$database" psql -X -U sentinel -d sentinel -Atc "SELECT count(*) FROM public.incident_summaries WHERE model_used='stub'")" = 3
helm history "$release" -n "$namespace"
echo "Verified restricted admission, three core APIs, TLS warehouse, upgrade and rollback; three unique events per persistence path"
