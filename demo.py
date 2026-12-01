"""
demo.py - Starts both services and runs the three tests:

  1. Successful checkout -> payment requests
  2. Failure: Payment delay (2s) longer than Checkout timeout (1s)
  3. Recovery: remove the delay, requests succeed again

Then it follows one failed trace ID through both log files.

Run:  python demo.py
"""

import json
import os
import subprocess
import sys
import time

import client

HERE = os.path.dirname(os.path.abspath(__file__))
LOGS = os.path.join(HERE, "logs")


def say(msg):
    ts = time.strftime("%H:%M:%S") + f".{int(time.time() * 1000) % 1000:03d}"
    print(f"{ts} >>>>> CLIENT   {msg}", flush=True)


def banner(text):
    print("\n" + "=" * 78 + f"\n {text}\n" + "=" * 78, flush=True)


def show_metrics():
    c, p = client.metrics()
    keys = ["requests_total", "success_count", "failure_count", "error_rate",
            "avg_latency_ms", "last5_error_rate", "last5_avg_latency_ms"]
    print("\n  CHECKOUT /metrics: " + json.dumps({k: c[k] for k in keys}), flush=True)
    print("  PAYMENT  /metrics: " + json.dumps({k: p[k] for k in ["requests_total", "success_count", "avg_latency_ms"]}), flush=True)
    return c


def run_orders(start, count):
    results = []
    for i in range(start, start + count):
        code, body = client.checkout(f"order-{i}", 20 + i)
        say(f"order-{i} -> HTTP {code} {body['status']} trace_id={body['trace_id']} latency={body['latency_ms']}ms"
            + (f" reason={body['reason']}" if code != 200 else ""))
        results.append((code, body))
    return results


def wait_ready():
    for _ in range(50):
        try:
            client.metrics(); return
        except Exception:
            time.sleep(0.1)
    raise RuntimeError("services did not start")


def main():
    os.makedirs(LOGS, exist_ok=True)
    for f in ("checkout.log", "payment.log"):
        open(os.path.join(LOGS, f), "w").close()  # fresh logs for this run

    py = sys.executable
    procs = [
        subprocess.Popen([py, "-u", os.path.join(HERE, "payment_service.py"), "--port", "9002"]),
        subprocess.Popen([py, "-u", os.path.join(HERE, "checkout_service.py"), "--port", "9001",
                          "--payment", "http://127.0.0.1:9002", "--timeout", "1.0"]),
    ]
    checks = []
    try:
        wait_ready()

        banner("TEST 1: SUCCESSFUL CHECKOUT -> PAYMENT")
        r1 = run_orders(1, 3)
        m1 = show_metrics()
        checks.append(("Test 1: checkouts succeed", all(c == 200 for c, _ in r1)))

        banner("TEST 2: FAILURE - payment delay 2.0s > checkout timeout 1.0s")
        client.set_delay(2.0)
        say("added 2.0s delay to the payment service")
        r2 = run_orders(4, 3)
        time.sleep(1.5)  # let the slow payments finish so their log lines show up
        alive = client.metrics()[0]["requests_total"] == 6
        say(f"checkout service still responding to /metrics: {alive}")
        m2 = show_metrics()
        checks.append(("Test 2: checkout detects timeout (HTTP 504)", all(c == 504 for c, _ in r2)))
        checks.append(("Test 2: checkout keeps running after timeouts", alive))

        failed_trace = r2[0][1]["trace_id"]
        banner(f"FOLLOWING FAILED TRACE {failed_trace} ACROSS BOTH SERVICES")
        found = {}
        for svc in ("checkout", "payment"):
            with open(os.path.join(LOGS, f"{svc}.log")) as f:
                lines = [l.rstrip() for l in f if f"trace_id={failed_trace}" in l]
            found[svc] = lines
            print(f"\n  $ grep trace_id={failed_trace} logs/{svc}.log", flush=True)
            for l in lines:
                print("  " + l, flush=True)
        checks.append(("Test 2: trace ID appears in both services' logs", bool(found["checkout"] and found["payment"])))

        banner("TEST 3: RECOVERY - delay removed")
        client.set_delay(0)
        say("removed the payment delay")
        r3 = run_orders(7, 5)
        m3 = show_metrics()
        checks.append(("Test 3: requests succeed again", all(c == 200 for c, _ in r3)))
        checks.append(("Test 3: error rate goes down", m3["error_rate"] < m2["error_rate"] and m3["last5_error_rate"] == 0))
        checks.append(("Test 3: latency back to normal", m3["last5_avg_latency_ms"] < 100))

        banner("METRICS BY PHASE (checkout service)")
        print(f"  {'phase':<22}{'total':>6}{'ok':>5}{'fail':>6}{'error_rate':>12}{'last5_latency_ms':>18}")
        for name, m in (("after test 1 (normal)", m1), ("after test 2 (delay)", m2), ("after test 3 (fixed)", m3)):
            print(f"  {name:<22}{m['requests_total']:>6}{m['success_count']:>5}{m['failure_count']:>6}"
                  f"{m['error_rate']:>12}{m['last5_avg_latency_ms']:>18}")

        banner("SUMMARY")
        for name, ok in checks:
            print(f"  [{'PASS' if ok else 'FAIL'}] {name}", flush=True)
        if not all(ok for _, ok in checks):
            sys.exit(1)
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            p.wait()


if __name__ == "__main__":
    main()
