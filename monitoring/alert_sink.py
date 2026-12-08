"""Private, bounded local demonstration receiver; never forwards alert payloads."""
import hashlib
import ipaddress
import json
import os
import re
import socket
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, HTTPServer

MAX_BODY = 1024 * 1024
MAX_ALERTS = 512
MAX_TRANSITIONS = 4096


class NotificationState:
    def __init__(self, fail_first=False):
        self.seen = OrderedDict()
        self.requests = 0
        self.failures = 0
        self.duplicates = 0
        self.firing = 0
        self.resolved = 0
        self.fail_first = fail_first

    def accept(self, message):
        if not isinstance(message, dict) or message.get("version") != "4":
            raise ValueError("invalid webhook version")
        alerts = message.get("alerts")
        if not isinstance(alerts, list) or not 1 <= len(alerts) <= MAX_ALERTS:
            raise ValueError("invalid alert count")
        if message.get("truncatedAlerts", 0) != 0:
            raise ValueError("truncated notification")
        transitions = []
        for alert in alerts:
            if not isinstance(alert, dict):
                raise ValueError("invalid alert")
            fingerprint, start, status = alert.get("fingerprint"), alert.get("startsAt"), alert.get("status")
            if not isinstance(fingerprint, str) or not re.fullmatch(r"[0-9a-f]{16}", fingerprint):
                raise ValueError("invalid fingerprint")
            if not isinstance(start, str) or not 1 <= len(start) <= 64:
                raise ValueError("invalid start time")
            if status not in ("firing", "resolved"):
                raise ValueError("invalid status")
            key = hashlib.sha256(json.dumps([fingerprint, start, status]).encode()).digest()
            transitions.append((key, status))
        # Validate the entire batch before changing counters.
        self.requests += 1
        if self.fail_first:
            self.fail_first = False
            self.failures += 1
            return False
        for key, status in transitions:
            if key in self.seen:
                self.duplicates += 1
                self.seen.move_to_end(key)
                continue
            self.seen[key] = None
            if len(self.seen) > MAX_TRANSITIONS:
                self.seen.popitem(last=False)
            if status == "firing":
                self.firing += 1
            else:
                self.resolved += 1
        return True

    def stats(self):
        return {
            "requests": self.requests, "failures": self.failures, "duplicates": self.duplicates,
            "firing": self.firing, "resolved": self.resolved, "remembered": len(self.seen),
        }


class Receiver(HTTPServer):
    def __init__(self, address, state):
        self.state = state
        super().__init__(address, Handler)

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(5)
        return sock, address


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def reply(self, status, body):
        encoded = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self):
        if self.path == "/health":
            self.reply(200, {"status": "ok"})
        elif self.path == "/stats":
            self.reply(200, self.server.state.stats())
        else:
            self.reply(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/alerts":
            self.reply(404, {"error": "not found"})
            return
        try:
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or self.headers.get("Transfer-Encoding"):
                raise ValueError("invalid body framing")
            size = int(lengths[0])
            if not 1 <= size <= MAX_BODY:
                self.reply(413, {"error": "body outside limits"})
                return
            body = self.rfile.read(size)
            if len(body) != size:
                raise ValueError("incomplete body")
            accepted = self.server.state.accept(json.loads(body))
        except (ValueError, OSError, RecursionError):
            self.reply(400, {"error": "invalid notification"})
            return
        if not accepted:
            self.reply(503, {"error": "simulated temporary failure"})
            return
        print(json.dumps(self.server.state.stats()), flush=True)
        self.reply(200, {"status": "accepted"})


def bind_address(host):
    address = ipaddress.ip_address(socket.gethostbyname(host))
    if not (address.is_loopback or address.is_private) or address.is_unspecified or address.is_multicast or address.is_link_local or address.is_reserved:
        raise ValueError("receiver requires an explicit private IPv4 address")
    return str(address)


if __name__ == "__main__":
    Receiver((bind_address(os.getenv("ALERT_SINK_BIND_HOST", "127.0.0.1")), 8080), NotificationState(
        fail_first=os.getenv("ALERT_SINK_FAIL_FIRST", "false") == "true"
    )).serve_forever()
