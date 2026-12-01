"""
payment_service.py - The Payment Service.

  POST /pay            charge an order (reads the X-Trace-ID header)
  POST /admin/delay    {"seconds": N} adds an artificial delay (0 removes it)
  GET  /metrics        success/failure counts and latency

Run:  python payment_service.py --port 9002
"""

import argparse
import json
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from obs import Logger, Metrics

logger = Logger("payment")
metrics = Metrics()
state = {"delay": 0.0}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            # the caller already gave up (e.g. checkout timed out)
            pass

    def read_json(self):
        n = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        if self.path == "/metrics":
            return self.send_json(200, {"service": "payment", "delay_seconds": state["delay"], **metrics.snapshot()})
        self.send_json(404, {"error": "not found"})

    def do_POST(self):
        if self.path == "/admin/delay":
            state["delay"] = float(self.read_json().get("seconds", 0))
            logger.log("WARN", "-", "delay_changed", delay_s=state["delay"])
            return self.send_json(200, {"delay_seconds": state["delay"]})

        if self.path == "/pay":
            trace_id = self.headers.get("X-Trace-ID", "missing")
            body = self.read_json()
            start = time.time()
            logger.log("INFO", trace_id, "payment_received", order_id=body.get("order_id"), amount=body.get("amount"))
            if state["delay"]:
                time.sleep(state["delay"])  # simulated slow payment provider
            payment_id = "pay_" + uuid.uuid4().hex[:8]
            latency = (time.time() - start) * 1000
            metrics.record(True, latency)
            logger.log("INFO", trace_id, "payment_done", payment_id=payment_id, latency_ms=f"{latency:.1f}")
            return self.send_json(200, {"status": "paid", "payment_id": payment_id, "trace_id": trace_id})

        self.send_json(404, {"error": "not found"})


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=9002)
    a = p.parse_args()
    logger.log("INFO", "-", "service_started", port=a.port)
    ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()
