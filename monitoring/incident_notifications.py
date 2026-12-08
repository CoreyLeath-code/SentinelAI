"""Reference local incident notification worker and durable receipt endpoint."""
import hashlib
import hmac
import http.client
import json
import os
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer

import psycopg2
from alert_sink import bind_address


def query(dsn, statement, params):
    conn = psycopg2.connect(dsn, connect_timeout=3, options="-c statement_timeout=3000 -c lock_timeout=2000")
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(statement, params)
                return cur.fetchone()
    finally:
        conn.close()


def validated_token(token):
    if not 32 <= len(token) <= 512 or not token.isascii() or any(not c.isprintable() or c.isspace() for c in token):
        raise ValueError("invalid notification credential")
    return token


def deliver_one(dsn, host, port, token):
    lease = str(uuid.uuid4())
    item = query(dsn, "SELECT * FROM public.claim_incident_notification(%s::uuid)", (lease,))
    if item is None:
        return "idle"
    audit_id, _ = item
    accepted = False
    connection = http.client.HTTPConnection(bind_address(host), port, timeout=5)
    try:
        connection.request("POST", "/incident-notifications", json.dumps({"audit_id": audit_id}),
                           {"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        response = connection.getresponse()
        accepted = response.status == 204
    except (OSError, http.client.HTTPException):
        pass
    finally:
        connection.close()
    settled = query(dsn, "SELECT public.settle_incident_notification(%s,%s::uuid,%s)", (audit_id, lease, accepted))[0]
    if not settled:
        return "lease_lost"
    return "delivered" if accepted else "retry"


class ReceiptServer(HTTPServer):
    def __init__(self, address, dsn, token):
        self.dsn = dsn
        self.token_digest = hashlib.sha256(validated_token(token).encode()).digest()
        super().__init__(address, ReceiptHandler)

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(5)
        return sock, address


class ReceiptHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def reply(self, code):
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def do_GET(self):
        if self.path != "/metrics":
            self.reply(404)
            return
        # Aggregate-only metrics on the same private loopback reference listener.
        lines = []
        try:
            row = query(self.server.dsn, "SELECT * FROM public.incident_notification_health()", ())
            if row is None:
                raise ValueError("missing notification budget")
            names = ("pending", "quarantined", "retrying", "expired_leases",
                     "oldest_pending_seconds", "capacity", "ledger_consistent")
            lines.append("sentinel_incident_notification_snapshot_ok 1")
            for name, value in zip(names, row):
                lines.append(f"sentinel_incident_notification_{name} {int(value) if isinstance(value, bool) else value}")
        except (psycopg2.Error, ValueError):
            lines = ["sentinel_incident_notification_snapshot_ok 0"]
        body = ("\n".join(lines) + "\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/incident-notifications":
            self.reply(404)
            return
        auth = self.headers.get_all("Authorization", [])
        supplied = auth[0][7:] if len(auth) == 1 and auth[0].startswith("Bearer ") else ""
        if len(supplied) > 512 or not hmac.compare_digest(hashlib.sha256(supplied.encode()).digest(), self.server.token_digest):
            self.reply(401)
            return
        try:
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or self.headers.get("Transfer-Encoding"):
                raise ValueError("invalid framing")
            size = int(lengths[0])
            if not 1 <= size <= 1024:
                self.reply(413)
                return
            body = self.rfile.read(size)
            if len(body) != size:
                raise ValueError("incomplete body")
            message = json.loads(body)
            if not isinstance(message, dict) or set(message) != {"audit_id"}:
                raise ValueError("invalid notification")
            audit_id = message["audit_id"]
            if type(audit_id) is not int or not 1 <= audit_id <= 9223372036854775807:
                raise ValueError("invalid identity")
        except (ValueError, OSError, RecursionError):
            self.reply(400)
            return
        try:
            accepted = query(self.server.dsn, "SELECT public.receive_incident_notification(%s)", (audit_id,))[0]
        except psycopg2.Error:
            self.reply(503)
            return
        self.reply(204 if accepted else 404)


def main():
    token = validated_token(os.environ["INCIDENT_NOTIFICATION_TOKEN"])
    dsn = os.environ["INCIDENT_NOTIFICATION_DATABASE_URL"]
    host = os.getenv("INCIDENT_NOTIFICATION_HOST", "127.0.0.1")
    port = int(os.getenv("INCIDENT_NOTIFICATION_PORT", "8088"))
    if sys.argv[1:] == ["receiver"]:
        with ReceiptServer((bind_address(host), port), dsn, token) as server:
            server.serve_forever()
    elif sys.argv[1:] == ["worker"]:
        while True:
            try:
                outcome = deliver_one(dsn, host, port, token)
                if outcome != "idle":
                    print("incident notification:", outcome, flush=True)
            except (psycopg2.Error, OSError, ValueError):
                outcome = "unavailable"
                print("incident notification unavailable", flush=True)
            if outcome != "delivered":
                time.sleep(1)
    else:
        raise SystemExit("usage: incident_notifications.py receiver|worker")


if __name__ == "__main__":
    main()
