"""Exercise real network-policy enforcement from disposable in-cluster pods."""
import json
import subprocess
import sys
import time
from pathlib import Path

CONNECT = """
import socket,sys
try:
    with socket.create_connection((sys.argv[1], int(sys.argv[2])), timeout=3):
        print("connected")
except (TimeoutError, ConnectionRefusedError, ConnectionResetError):
    print("blocked")
"""


def kubectl(namespace, *args, data=None):
    return subprocess.check_output(
        ["kubectl", "-n", namespace, *args], input=data, text=True, timeout=190,
    ).strip()


def probe(namespace, pod, host, port):
    return kubectl(namespace, "exec", pod, "--", "python", "-c", CONNECT, host, str(port))


def assert_connections(namespace, pod, targets, expected):
    for host, port in targets:
        actual = probe(namespace, pod, host, port)
        assert actual == expected, (namespace, pod, host, port, actual, expected)


def create_probe(namespace, name, image, access=None, listener=False):
    labels = {"app": "isolation-probe"}
    if access:
        labels["sentinelai-access"] = access
    command = ["python", "-m", "http.server", "18081", "--bind", "0.0.0.0"] if listener else [
        "python", "-c", "import time; time.sleep(1800)"
    ]
    pod = {
        "apiVersion": "v1", "kind": "Pod", "metadata": {"name": name, "labels": labels},
        "spec": {
            "automountServiceAccountToken": False, "restartPolicy": "Never",
            "securityContext": {
                "runAsNonRoot": True, "runAsUser": 10001, "runAsGroup": 10001,
                "seccompProfile": {"type": "RuntimeDefault"},
            },
            "containers": [{
                "name": "probe", "image": image, "command": command,
                "securityContext": {
                    "allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True,
                    "capabilities": {"drop": ["ALL"]},
                },
                "resources": {
                    "requests": {"cpu": "10m", "memory": "32Mi"},
                    "limits": {"cpu": "200m", "memory": "128Mi"},
                },
            }],
        },
    }
    kubectl(namespace, "apply", "-f", "-", data=json.dumps(pod))
    kubectl(namespace, "wait", "--for=condition=Ready", "pod/" + name, "--timeout=150s")


def pod_ip(namespace, pod):
    return json.loads(kubectl(namespace, "get", "pod", pod, "-o", "json"))["status"]["podIP"]


def main(directory, namespace, db_ip):
    image = (directory / "guard.image").read_text().strip()
    other = "sentinel-cross-namespace-ci"
    kubectl(namespace, "create", "namespace", other)
    kubectl(other, "label", "namespace", other, "pod-security.kubernetes.io/enforce=restricted")
    create_probe(namespace, "allowed-client", image, "api-client")
    create_probe(namespace, "allowed-monitor", image, "monitoring")
    create_probe(namespace, "denied-client", image)
    create_probe(other, "cross-client", image, "api-client")
    create_probe(namespace, "unrelated-listener", image, listener=True)
    listener = pod_ip(namespace, "unrelated-listener")
    targets = []
    workloads = []
    for component, port in (("ingestion", 8080), ("drift", 7070), ("guard", 8000)):
        service = json.loads(kubectl(namespace, "get", "svc", "staging-" + component, "-o", "json"))
        targets.append((service["spec"]["clusterIP"], port))
        pods = json.loads(kubectl(namespace, "get", "pods", "-l",
                                  "app.kubernetes.io/instance=staging,app.kubernetes.io/component=" + component,
                                  "-o", "json"))["items"]
        assert len(pods) == (2 if component == "ingestion" else 1)
        for pod in pods:
            targets.append((pod["status"]["podIP"], port))
            workloads.append((component, pod["metadata"]["name"]))

    # Establish positive controls before testing denied paths. This detects
    # false positives caused by a broken CNI, listener or application.
    for _ in range(15):
        if probe(namespace, "denied-client", listener, 18081) == "connected":
            break
        time.sleep(1)
    else:
        raise AssertionError("unrelated listener not reachable from unselected pod")
    assert_connections(namespace, "allowed-client", targets, "connected")
    assert_connections(namespace, "allowed-monitor", targets, "connected")
    assert_connections(namespace, "denied-client", targets, "blocked")
    assert_connections(other, "cross-client", targets, "blocked")

    # Check database and DNS allow paths and unrelated destination denial from
    # each actual service pod, including both ingestion replicas.
    for component, pod in workloads:
        if component == "ingestion":
            kubectl(namespace, "exec", pod, "--", "nslookup", "kubernetes.default.svc.cluster.local")
            # BusyBox wget reaches the controlled HTTP listener only if egress leaks.
            command = ["kubectl", "-n", namespace, "exec", pod, "--", "wget",
                       "-T", "3", "-qO-", "http://" + listener + ":18081/"]
            result = subprocess.run(command, capture_output=True, text=True, timeout=15)
            assert result.returncode == 1, (pod, result.returncode, "unrelated egress unexpectedly reachable")
            kubectl(namespace, "exec", pod, "--", "wget", "-qO-", "http://127.0.0.1:8080/ready")
        else:
            kubectl(namespace, "exec", pod, "--", "python", "-c",
                    "import socket; socket.getaddrinfo('kubernetes.default.svc.cluster.local', 443)")
            assert_connections(namespace, pod, [(db_ip, 5432)], "connected")
            assert_connections(namespace, pod, [(listener, 18081)], "blocked")
    assert_connections(namespace, "allowed-client", targets, "connected")
    assert_connections(namespace, "denied-client", [(listener, 18081)], "connected")
    print(json.dumps({
        "result": "passed", "service_and_pod_destinations": len(targets),
        "allowed_client_and_monitor_checks": 2 * len(targets),
        "denied_same_and_cross_namespace_checks": 2 * len(targets),
        "workload_egress_checks": len(workloads),
    }), flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2], sys.argv[3])
