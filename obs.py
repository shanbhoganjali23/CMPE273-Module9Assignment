"""
obs.py - Small shared helpers for logging and metrics.

Each service writes structured log lines (key=value) to the terminal and to
logs/<service>.log, and keeps simple counters for /metrics.
"""

import os
import threading
import time

LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")


class Logger:
    def __init__(self, service):
        self.service = service
        os.makedirs(LOG_DIR, exist_ok=True)
        self.file = open(os.path.join(LOG_DIR, f"{service}.log"), "a", buffering=1)
        self.lock = threading.Lock()

    def log(self, level, trace_id, event, **fields):
        ts = time.strftime("%H:%M:%S") + f".{int(time.time() * 1000) % 1000:03d}"
        extra = " ".join(f"{k}={v}" for k, v in fields.items())
        line = f"{ts} {level:5} service={self.service:8} trace_id={trace_id} event={event} {extra}".rstrip()
        with self.lock:
            print(line, flush=True)
            self.file.write(line + "\n")


class Metrics:
    def __init__(self):
        self.lock = threading.Lock()
        self.total = self.success = self.failure = 0
        self.latencies = []  # ms, every request
        self.recent = []     # (ok, latency) for the last 5 requests

    def record(self, ok, latency_ms):
        with self.lock:
            self.total += 1
            if ok:
                self.success += 1
            else:
                self.failure += 1
            self.latencies.append(latency_ms)
            self.recent = (self.recent + [(ok, latency_ms)])[-5:]

    def snapshot(self):
        with self.lock:
            avg = sum(self.latencies) / len(self.latencies) if self.latencies else 0
            r_err = sum(1 for ok, _ in self.recent if not ok) / len(self.recent) if self.recent else 0
            r_lat = sum(l for _, l in self.recent) / len(self.recent) if self.recent else 0
            return {
                "requests_total": self.total,
                "success_count": self.success,
                "failure_count": self.failure,
                "error_rate": round(self.failure / self.total, 3) if self.total else 0,
                "avg_latency_ms": round(avg, 1),
                "last5_error_rate": round(r_err, 3),
                "last5_avg_latency_ms": round(r_lat, 1),
            }
