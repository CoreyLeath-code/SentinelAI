"""Verify the opt-in worker chart's identity and network boundary."""
import ipaddress
import sys
from pathlib import Path

import yaml


def main(path):
    resources = [item for item in yaml.safe_load_all(path.read_text()) if item]
    assert len(resources) == 3
    by_kind = {item["kind"]: item for item in resources}
    assert set(by_kind) == {"ServiceAccount", "Deployment", "NetworkPolicy"}
    account = by_kind["ServiceAccount"]
    assert account["metadata"]["name"] == "sentinel-outbox-worker"
    assert account["metadata"]["annotations"]["eks.amazonaws.com/role-arn"] == (
        "arn:aws:iam::123456789012:role/sentinelai-outbox-irsa"
    )
    assert account["automountServiceAccountToken"] is False
    deployment = by_kind["Deployment"]["spec"]
    pod = deployment["template"]["spec"]
    assert deployment["replicas"] == 1
    assert deployment["strategy"]["type"] == "Recreate"
    assert pod["serviceAccountName"] == account["metadata"]["name"]
    assert pod["automountServiceAccountToken"] is False
    assert pod["securityContext"]["runAsNonRoot"] is True
    assert pod["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
    worker = pod["containers"][0]
    assert worker["command"] == ["/app/sentinel-ingestion"]
    assert worker["args"] == ["outbox-worker"]
    assert "@sha256:" in worker["image"]
    assert worker["securityContext"]["readOnlyRootFilesystem"] is True
    assert worker["securityContext"]["allowPrivilegeEscalation"] is False
    assert worker["securityContext"]["capabilities"]["drop"] == ["ALL"]
    env = {entry["name"]: entry for entry in worker["env"]}
    assert env["AWS_EC2_METADATA_DISABLED"]["value"] == "true"
    assert env["AWS_STS_REGIONAL_ENDPOINTS"]["value"] == "regional"
    assert env["OUTBOX_WORKER_DATABASE_URL"]["valueFrom"]["secretKeyRef"] == {
        "name": "outbox-db", "key": "database-url",
    }
    assert "AWS_ACCESS_KEY_ID" not in env and "AWS_SECRET_ACCESS_KEY" not in env
    policy = by_kind["NetworkPolicy"]["spec"]
    assert policy["podSelector"]["matchLabels"] == deployment["template"]["metadata"]["labels"]
    assert policy["ingress"] == []
    assert set(policy["policyTypes"]) == {"Ingress", "Egress"}
    assert len(policy["egress"]) == 3
    assert policy["egress"][1]["ports"] == [{"protocol": "TCP", "port": 5432}]
    assert policy["egress"][2]["ports"] == [{"protocol": "TCP", "port": 443}]
    for rule in policy["egress"][1:]:
        for target in rule["to"]:
            assert ipaddress.ip_network(target["ipBlock"]["cidr"]).num_addresses == 1
    print("Verified dedicated IRSA worker, private network policy and restricted pod configuration")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
