"""Disposable CI-only metric fixture; no temporary files or public listener."""
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

from alert_sink import bind_address


class Fixture(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/metrics":
            self.send_error(404)
            return
        body = f"sentinel_outbox_dead_letters {self.server.value}\n".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/clear" or self.headers.get("Content-Length") != "0" or self.headers.get("Transfer-Encoding"):
            self.send_error(400)
            return
        self.server.value = 0
        self.send_response(204)
        self.end_headers()

    def log_message(self, *_args):
        pass


if __name__ == "__main__":
    with HTTPServer((bind_address(os.getenv("ALERT_FIXTURE_BIND_HOST", "127.0.0.1")), 8080), Fixture) as server:
        server.value = 1
        server.serve_forever()
