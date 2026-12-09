#!/usr/bin/env python3
"""Check the encrypted profile's shared namespace and denied plaintext listener."""
import json
import subprocess


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


def inspect(service):
    cid = docker("compose", "ps", "-q", service)
    assert cid, service
    return json.loads(docker("inspect", cid))[0]


dashboard = inspect("streamlit-dashboard")
proxy = inspect("dashboard-backend-proxy")
assert proxy["HostConfig"]["NetworkMode"] == "container:" + dashboard["Id"]
assert not docker("port", proxy["Id"])
assert not docker("port", dashboard["Id"])
assert dashboard["State"]["Running"] and proxy["State"]["Running"]

# Positive control: the gateway can reach the TLS listener. Streamlit's
# cleartext port must be unreachable on every non-loopback interface.
for network in dashboard["NetworkSettings"]["Networks"].values():
    assert network["IPAddress"]
    docker("compose", "exec", "-T", "streamlit-dashboard", "python", "-c",
           "import socket,sys; s=socket.socket(); s.settimeout(2); "
           "result=s.connect_ex((sys.argv[1],8502)); s.close(); "
           "assert result != 0, 'plaintext listener reachable on network IP'", network["IPAddress"])
docker("compose", "exec", "-T", "dashboard-gateway", "sh", "-ec",
       "nc -z -w 2 streamlit-dashboard 8501; if nc -z -w 2 streamlit-dashboard 8502; then exit 1; fi")

# The actual dashboard client must successfully verify each API server.
docker("compose", "exec", "-T", "streamlit-dashboard", "python", "-c",
       "import os,requests; "
       "urls=[os.environ[k] for k in ('INGESTION_URL','DRIFT_ENGINE_URL','LLM_GUARD_URL')]; "
       "assert all(u.startswith('https://') for u in urls); "
       "assert all(requests.get(u+'/health',timeout=5,allow_redirects=False).status_code==200 for u in urls)")
print("Verified shared dashboard namespace, loopback isolation and encrypted API client routes")
