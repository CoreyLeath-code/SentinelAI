"""Disposable CI-only metric fixture."""
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


class Fixture(BaseHTTPRequestHandler):
    def do_GET(self):
        value_file = Path("/tmp/alert-fixture-value")
        value = value_file.read_text().strip() if value_file.exists() else "1"
        body = f"sentinel_outbox_dead_letters {int(value)}\n".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 8080), Fixture).serve_forever()
