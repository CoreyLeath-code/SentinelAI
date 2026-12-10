# Reference security acceptance — v0.2.0

Scope: the checked-in four application images and disposable encrypted, segmented Compose reference deployment, with separate optional authenticated monitoring access and disposable Kubernetes isolation checks. This is repository engineering acceptance, not authorization to deploy to a real environment, a complete third-party infrastructure scan, or a production penetration test.

## Evidence matrix

| Control | Verified repository evidence | Boundary |
| --- | --- | --- |
| HTTP route and data-flow inventory; service authentication | [Route threat model](http-route-threat-model.md); [API TLS and private route contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48450824545/job/148826441172) | Shared service credentials, not individual or tenant RBAC; Streamlit framework HTTP/WebSocket paths require gateway Basic auth |
| Verified ingress and backend transport, isolated data planes, least-privilege warehouse | [Combined encrypted segmented and dashboard mTLS contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48450824545/job/148826441320) | Reference profile only; no blanket application-wide mTLS or per-port Compose firewall claim |
| Credential rotation, negative authentication and log privacy | Same combined contract: maintenance-window rotation passed; API TLS contract: structured request correlation and privacy passed | Not a live rotation, zero downtime, certificate revocation or full privacy certification |
| SSRF and prompt-injection review | [Guard privacy](guard-privacy.md), [Guard security contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48450824545/job/148826441549), [reference integration suite](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48450824545) | Dashboard upstream URLs and Guard configured model endpoint remain trusted configuration; LLM output is advisory and may be manipulated |
| Monitoring access | [Authenticated monitoring TLS and Grafana query contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48450824545/job/148826441213) | Separate opt-in monitoring overlay; Grafana browser endpoint stays loopback-only unless separately reviewed TLS ingress is configured; private exporter transport remains HTTP |
| Kubernetes isolation | [Calico isolation contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48450824545/job/148826441211) | Disposable cluster; not actual EKS/network-policy enforcement evidence |
| Supply chain and restricted runtime | [PR #190 enforcing scans](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48453419635), [PR #188 restricted runtime and scans](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48450824626) | Zero reported HIGH/CRITICAL findings across four application images in these tested sources; third-party infrastructure images and final exact-main evidence remain separate |

## Mandatory deployment review (not completed by reference CI)

Before exposing any service, review actual ingress TLS, operator identity, trust roots, network reachability, per-service credentials, private metrics, warehouse roles, data retention, upstream model and telemetry privacy, supporting image inventories, restore and incident response. Default development configuration is for isolated synthetic data only; use the encrypted segmented reference profile and provision environment-specific credentials. Do not enable external model or AWS delivery until its separate authorization, connectivity and data handling review is complete. No vulnerability exception is granted.

The scoped Phase 2 engineering acceptance is supported by the merged reference contracts; actual environment authorization remains a separate requirement. Phase 5 live AWS/EKS evidence and Phase 7 final exact-source checks, digest promotion and publication remain open. No final release authorization is established here.
