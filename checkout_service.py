"""
checkout_service.py - The Checkout Service.

  POST /checkout   {"order_id", "amount"} -> calls the Payment Service
  GET  /metrics    success/failure counts, error rate, latency

Every checkout gets a trace ID (or reuses the caller's X-Trace-ID) and passes it
to the Payment Service in the X-Trace-ID header, so one request can be followed
through both services' logs.

If Payment takes longer than --timeout seconds, checkout gives up, logs the
failure, returns 504, and keeps running.

Run:  python checkout_service.py --port 9001 --payment http://127.0.0.1:9002 --timeout 1.0
"""

import argparse
import json
import socket
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from obs import Logger, Metrics

logger = Logger("checkout")
metrics = Metrics()
config = {"payment": "http://127.0.0.1:9002", "timeout": 1.0}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/metrics":
            return self.send_json(200, {"service": "checkout", "timeout_seconds": config["timeout"], **metrics.snapshot()})
        self.send_json(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/checkout":
            return self.send_json(404, {"error": "not found"})

        n = int(self.headers.get("Content-Length", 0))
        order = json.loads(self.rfile.read(n) or b"{}")
        trace_id = self.headers.get("X-Trace-ID") or uuid.uuid4().hex[:12]
        start = time.time()
        logger.log("INFO", trace_id, "checkout_started", order_id=order.get("order_id"), amount=order.get("amount"))

        req = urllib.request.Request(
            config["payment"] + "/pay",
            data=json.dumps(order).encode(),
            headers={"Content-Type": "application/json", "X-Trace-ID": trace_id},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=config["timeout"]) as r:
                payment = json.loads(r.read())
            latency = (time.time() - start) * 1000
            metrics.record(True, latency)
            logger.log("INFO", trace_id, "checkout_success", payment_id=payment["payment_id"], latency_ms=f"{latency:.1f}")
            self.send_json(200, {"status": "success", "trace_id": trace_id, "payment_id": payment["payment_id"],
                                 "latency_ms": round(latency, 1)})
        except (socket.timeout, TimeoutError) as e:
            self.fail(trace_id, start, 504, "payment_timeout", f"payment took longer than {config['timeout']}s")
        except urllib.error.URLError as e:
            if isinstance(e.reason, (socket.timeout, TimeoutError)):
                self.fail(trace_id, start, 504, "payment_timeout", f"payment took longer than {config['timeout']}s")
            else:
                self.fail(trace_id, start, 502, "payment_unreachable", str(e.reason))

    def fail(self, trace_id, start, code, reason, detail):
        latency = (time.time() - start) * 1000
        metrics.record(False, latency)
        logger.log("ERROR", trace_id, "checkout_failed", reason=reason, latency_ms=f"{latency:.1f}")
        self.send_json(code, {"status": "failed", "trace_id": trace_id, "reason": reason, "detail": detail,
                              "latency_ms": round(latency, 1)})


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=9001)
    p.add_argument("--payment", default="http://127.0.0.1:9002")
    p.add_argument("--timeout", type=float, default=1.0, help="seconds to wait for Payment")
    a = p.parse_args()
    config.update(payment=a.payment, timeout=a.timeout)
    logger.log("INFO", "-", "service_started", port=a.port, payment_timeout_s=a.timeout)
    ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()
