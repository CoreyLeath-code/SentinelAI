#!/usr/bin/env python3
"""Verify runtime network membership, host bindings, and forbidden TCP paths."""
import json
import subprocess


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


def inspect(service):
    cid = docker("compose", "ps", "-q", service)
    assert cid, service
    return json.loads(docker("inspect", cid))[0]


services = {
    "postgres": {"db-ingestion", "db-guard", "db-dashboard", "db-provision"},
    "ingestion-service": {"db-ingestion", "ingestion-plane"},
    "ingestion-load-balancer": {"api-edge", "ingestion-plane", "gateway-metrics"},
    "nginx-prometheus-exporter": {"gateway-metrics", "exporter-metrics"},
    "drift-engine": {"drift-plane"},
    "llm-guard": {"db-guard", "guard-plane"},
    "ai-api-gateway": {"api-edge", "drift-plane", "guard-plane"},
    "streamlit-dashboard": {"db-dashboard", "dashboard-edge", "ingestion-plane",
                            "drift-plane", "guard-plane"},
    "dashboard-gateway": {"dashboard-edge", "browser-edge"},
    "prometheus": {"ingestion-plane", "drift-plane", "guard-plane",
                   "exporter-metrics", "monitoring-plane"},
    "grafana": {"monitoring-plane", "grafana-edge"},
}
records = {name: inspect(name) for name in services}
for name, expected in services.items():
    networks = records[name]["NetworkSettings"]["Networks"]
    labels = set()
    for network in networks:
        metadata = json.loads(docker("network", "inspect", network))[0]
        label = metadata["Labels"]["com.docker.compose.network"]
        labels.add(label)
        assert metadata["Internal"] == (label not in {"api-edge", "browser-edge", "grafana-edge"}), label
    assert labels == expected, (name, labels, expected)
    if name not in {"ingestion-load-balancer", "ai-api-gateway", "dashboard-gateway", "grafana"}:
        assert not docker("port", records[name]["Id"]), name

# Test IP reachability rather than DNS alone; DNS isolation is not sufficient.
# Drift has no legitimate database access, including through host-published ports.
for network in records["postgres"]["NetworkSettings"]["Networks"].values():
    address = network["IPAddress"]
    assert address
    docker("compose", "exec", "-T", "drift-engine", "python", "-c",
           "import socket,sys; s=socket.socket(); s.settimeout(2); "
           "result=s.connect_ex((sys.argv[1],5432)); s.close(); "
           "assert result != 0, 'unexpected warehouse reachability'", address)
print("Network membership, private ports and forbidden drift-to-database connections passed")
