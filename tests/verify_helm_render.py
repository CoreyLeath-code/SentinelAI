"""Structural contracts for the private Helm reference render."""
import ipaddress
import sys
from pathlib import Path

import yaml


def validate(path):
    resources = [item for item in yaml.safe_load_all(Path(path).read_text()) if item]
    assert len(resources) == 9
    ports = {"ingestion": 8080, "drift": 7070, "guard": 8000}
    for component, port in ports.items():
        name = "staging-" + component
        by_kind = {r["kind"]: r for r in resources if r["metadata"]["name"] == name}
        assert set(by_kind) == {"Deployment", "Service", "NetworkPolicy"}
        deployment = by_kind["Deployment"]["spec"]
        pod = deployment["template"]["spec"]
        labels = deployment["template"]["metadata"]["labels"]
        assert deployment["selector"]["matchLabels"] == labels
        assert labels["app.kubernetes.io/instance"] == "staging"
        assert deployment["replicas"] == (2 if component == "ingestion" else 1)
        assert deployment["strategy"]["rollingUpdate"] == {"maxUnavailable": 0, "maxSurge": 1}
        assert pod["automountServiceAccountToken"] is False
        assert pod["securityContext"]["runAsNonRoot"] is True
        assert pod["securityContext"]["runAsUser"] == 10001
        assert pod["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
        container = pod["containers"][0]
        assert container["image"].startswith("example.invalid/")
        assert "@sha256:" in container["image"]
        assert container["ports"][0]["containerPort"] == port
        security = container["securityContext"]
        assert security["readOnlyRootFilesystem"] is True
        assert security["allowPrivilegeEscalation"] is False
        assert security["capabilities"]["drop"] == ["ALL"]
        assert container["resources"]["requests"]["cpu"]
        assert container["resources"]["limits"]["memory"]
        assert container["startupProbe"]["httpGet"]["path"] == "/health"
        assert container["livenessProbe"]["httpGet"]["path"] == "/health"
        assert container["readinessProbe"]["httpGet"]["path"] == ("/health" if component == "guard" else "/ready")
        env = {v["name"]: v for v in container["env"]}
        prefix = {"ingestion": "INGESTION", "drift": "DRIFT", "guard": "GUARD"}[component]
        assert env[prefix + "_AUTH_MODE"]["value"] == "required"
        assert env[prefix + "_BEARER_TOKEN"]["valueFrom"]["secretKeyRef"] == {
            "name": name, "key": "bearer-token"
        }
        db = "DRIFT_DATABASE_URL" if component == "drift" else "DATABASE_URL"
        assert env[db]["valueFrom"]["secretKeyRef"] == {"name": name, "key": "database-url"}
        if component == "ingestion":
            assert env["FIREHOSE_ENABLED"]["value"] == "false"
            assert env["FIREHOSE_OUTBOX_CAPTURE"]["value"] == "false"
        if component == "drift":
            assert env["DRIFT_PERSISTENCE_ENABLED"]["value"] == "true"
        if component == "guard":
            assert env["OLLAMA_HOST"]["value"] == "http://127.0.0.1:1"
        assert {v["name"] for v in pod["volumes"]} == {"tmp", "warehouse-ca"}
        svc = by_kind["Service"]["spec"]
        assert svc["type"] == "ClusterIP"
        assert svc["selector"] == labels
        assert svc["ports"][0]["port"] == port
        policy = by_kind["NetworkPolicy"]["spec"]
        assert policy["podSelector"]["matchLabels"] == labels
        assert set(policy["policyTypes"]) == {"Ingress", "Egress"}
        assert policy["ingress"][0]["ports"] == [{"protocol": "TCP", "port": port}]
        peers = policy["ingress"][0]["from"]
        assert {p["podSelector"]["matchLabels"]["sentinelai-access"] for p in peers} == {"api-client", "monitoring"}
        assert all(set(p) == {"podSelector"} for p in peers)
        assert len(policy["egress"]) == 2
        db_rule = policy["egress"][1]
        network = ipaddress.ip_network(db_rule["to"][0]["ipBlock"]["cidr"])
        assert network.num_addresses == 1
        assert db_rule["ports"] == [{"protocol": "TCP", "port": 5432}]
    print("Verified three private deployments, services and network policies")


if __name__ == "__main__":
    validate(sys.argv[1])
