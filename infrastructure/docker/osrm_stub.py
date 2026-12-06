"""Private HTTP placeholder for an unconfigured OSRM dataset."""

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class RoutingStub(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/healthz":
            self.send_json(200, {"status": "ok", "mode": "stub"})
        else:
            self.send_json(503, {"code": "DisabledDataset", "message": "No OSRM road graph is configured."})

    def send_json(self, status: int, result: dict[str, str]):
        body = json.dumps(result).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format, *_args):
        # Route URLs can contain private coordinates.
        return


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()
    with ThreadingHTTPServer((args.host, args.port), RoutingStub) as server:
        server.serve_forever()
