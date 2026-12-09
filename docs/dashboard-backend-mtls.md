# Dashboard backend mutual TLS

The optional mutual-TLS overlay requires a client certificate at the dashboard backend proxy. Only the dashboard edge gateway receives a client private key. The proxy trusts a dedicated client CA; issue client certificates exclusively to authorized dashboard gateways. The existing backend server CA remains separate and verifies the server identity. Edge Basic authentication remains required, and the Streamlit cleartext listener remains confined to the shared loopback namespace. This is gateway-to-backend mTLS, not browser client authentication or application-wide mTLS.

Provision:
- nginx/backend-tls/dashboard-client-ca/ca.crt: dedicated client CA certificate; do not mount the signing key.
- nginx/backend-tls/dashboard-client/tls.crt and tls.key: gateway client certificate (clientAuth EKU) and private key, readable by NGINX master only.
- Existing server certificate, server CA and dashboard edge TLS credentials as documented in [dashboard backend TLS](dashboard-backend-tls.md).

Append docker-compose.dashboard-backend-mtls.yml after docker-compose.dashboard-backend-tls.yml in the approved profile. Recreate/reload both proxies after rotating client/server credentials. Maintain separate trust roots and restrict CA issuance; any certificate accepted by the dedicated client CA with an appropriate purpose can authenticate, so this is not per-leaf allowlisting or automated revocation. Do not reuse the server CA for client issuance.

The dedicated disposable CI job reuses the existing dashboard authentication, HTTPS and WebSocket checks, tests denial without a client certificate, tests an untrusted client certificate, and verifies restoration of valid client trust. The full combined encrypted segmented deployment passed in [PR #161](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48340548933/job/148433454687) before this mTLS change (25 integration jobs and five benchmark jobs); the combined profile with this new overlay still requires separate validation. No claim of completed Phase 2 acceptance is made.
