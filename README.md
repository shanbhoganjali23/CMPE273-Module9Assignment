# Fault Tolerance & Observability Lab (Module 9)

For this lab I built two small services in Python: a **Checkout Service** and a **Payment Service**.
When an order comes in, Checkout calls Payment to charge it. I added logs, latency tracking,
success/failure counts, and a trace ID that gets passed between the two services. Then I made
Payment slow on purpose to see what the failure looks like and how the system recovers.

Everything uses the Python standard library, so there's nothing to install.

## Files

- `checkout_service.py` is the Checkout Service (port 9001). It creates a trace ID for each
  order, calls Payment with a 1 second timeout, and returns an error if Payment is too slow.
- `payment_service.py` is the Payment Service (port 9002). It has an extra endpoint so I can turn
  an artificial delay on and off.
- `obs.py` has the shared logging and metrics code.
- `client.py` is a small helper for sending orders, changing the delay, and checking metrics.
- `demo.py` starts both services, runs all three tests, and prints PASS or FAIL for each.
- `evidence/demo_output.txt` is the full terminal output from my run.
- `logs/checkout.log` and `logs/payment.log` are the log files each service wrote during that run.

## How to run it

You need Python 3.8 or newer.

```bash
python demo.py
```

That starts both services, runs the tests, and shuts them down at the end. It takes about 5 seconds.

To run the services yourself, open three terminals:

```bash
# terminal 1: payment service
python payment_service.py --port 9002

# terminal 2: checkout service (gives up on payment after 1 second)
python checkout_service.py --port 9001 --payment http://127.0.0.1:9002 --timeout 1.0

# terminal 3: try it out
python client.py checkout order-1 25     # should succeed
python client.py delay 2                 # make payment take 2 seconds
python client.py checkout order-2 25     # times out, returns 504
python client.py delay 0                 # remove the delay
python client.py checkout order-3 25     # works again
python client.py metrics                 # counts, error rate, latency
```

## Architecture

```
                POST /checkout              POST /pay
  +--------+   --------------->  +-----------------+  ---------------->  +-----------------+
  | Client |                     |    Checkout     |  X-Trace-ID header  |     Payment     |
  |        |   <---------------  |    :9001        |  <----------------  |     :9002       |
  +--------+   200 or 504        |  timeout = 1s   |                     |  delay on/off   |
                                 +--------+--------+                     +--------+--------+
                                          |                                       |
                                 logs/checkout.log                        logs/payment.log
                                 GET /metrics                             GET /metrics
```

Here's what each part of the observability does:

- **Request logs:** both services write a line for every step (started, done, failed) in a
  `key=value` format to the terminal and to their own log file.
- **Trace ID:** Checkout makes a random ID for each order and sends it to Payment in an
  `X-Trace-ID` header. Both services put that ID on every log line, so you can grep one ID and
  see the whole request in both services.
- **Latency:** each service times its own requests and logs `latency_ms`.
- **Success/failure count:** `GET /metrics` on each service returns total requests, successes,
  failures, error rate, average latency, plus the error rate and latency for the last 5 requests
  (so you can see recovery happen instead of waiting for the overall average to catch up).
- **Timeout handling:** if Payment doesn't answer within 1 second, Checkout catches the timeout,
  logs an `ERROR`, returns HTTP 504 with the trace ID, and keeps serving other requests.

## Results

Everything below comes from `evidence/demo_output.txt`.

### Test 1: Successful request

Three orders go through normally. You can see the same trace ID show up in Checkout, then in
Payment, then back in Checkout. Each request takes under 10 ms and the error rate is 0.

```
==============================================================================
 TEST 1: SUCCESSFUL CHECKOUT -> PAYMENT
==============================================================================
20:13:10.024 INFO  service=checkout trace_id=b06c400ce3be event=checkout_started order_id=order-1 amount=21
20:13:10.031 INFO  service=payment  trace_id=b06c400ce3be event=payment_received order_id=order-1 amount=21
20:13:10.031 INFO  service=payment  trace_id=b06c400ce3be event=payment_done payment_id=pay_38df8a47 latency_ms=0.1
20:13:10.031 INFO  service=checkout trace_id=b06c400ce3be event=checkout_success payment_id=pay_38df8a47 latency_ms=7.2
20:13:10.032 >>>>> CLIENT   order-1 -> HTTP 200 success trace_id=b06c400ce3be latency=7.2ms
20:13:10.032 INFO  service=checkout trace_id=51189ac81aee event=checkout_started order_id=order-2 amount=22
20:13:10.033 INFO  service=payment  trace_id=51189ac81aee event=payment_received order_id=order-2 amount=22
20:13:10.033 INFO  service=payment  trace_id=51189ac81aee event=payment_done payment_id=pay_675f3c01 latency_ms=0.1
20:13:10.033 INFO  service=checkout trace_id=51189ac81aee event=checkout_success payment_id=pay_675f3c01 latency_ms=0.7
20:13:10.033 >>>>> CLIENT   order-2 -> HTTP 200 success trace_id=51189ac81aee latency=0.7ms
20:13:10.033 INFO  service=checkout trace_id=63c582bfb06c event=checkout_started order_id=order-3 amount=23
20:13:10.034 INFO  service=payment  trace_id=63c582bfb06c event=payment_received order_id=order-3 amount=23
20:13:10.034 INFO  service=payment  trace_id=63c582bfb06c event=payment_done payment_id=pay_b06f85a1 latency_ms=0.1
20:13:10.034 INFO  service=checkout trace_id=63c582bfb06c event=checkout_success payment_id=pay_b06f85a1 latency_ms=0.6
20:13:10.035 >>>>> CLIENT   order-3 -> HTTP 200 success trace_id=63c582bfb06c latency=0.6ms

  CHECKOUT /metrics: {"requests_total": 3, "success_count": 3, "failure_count": 0, "error_rate": 0.0, "avg_latency_ms": 2.9, "last5_error_rate": 0.0, "last5_avg_latency_ms": 2.9}
  PAYMENT  /metrics: {"requests_total": 3, "success_count": 3, "avg_latency_ms": 0.1}
```

### Test 2: Timeout failure

I set a 2 second delay on Payment, which is longer than Checkout's 1 second timeout. All three
orders failed with HTTP 504 and `reason=payment_timeout` after about 1000 ms. The checkout
service didn't crash. It kept answering requests and `/metrics` afterward. The error rate jumped
to 0.5 (3 out of 6) and the recent average latency went from about 3 ms to about 600 ms.

```
==============================================================================
 TEST 2: FAILURE - payment delay 2.0s > checkout timeout 1.0s
==============================================================================
20:13:10.036 WARN  service=payment  trace_id=- event=delay_changed delay_s=2.0
20:13:10.037 >>>>> CLIENT   added 2.0s delay to the payment service
20:13:10.037 INFO  service=checkout trace_id=54645899e64e event=checkout_started order_id=order-4 amount=24
20:13:10.037 INFO  service=payment  trace_id=54645899e64e event=payment_received order_id=order-4 amount=24
20:13:11.039 ERROR service=checkout trace_id=54645899e64e event=checkout_failed reason=payment_timeout latency_ms=1001.4
20:13:11.039 >>>>> CLIENT   order-4 -> HTTP 504 failed trace_id=54645899e64e latency=1001.4ms reason=payment_timeout
20:13:11.040 INFO  service=checkout trace_id=ae5073b879b7 event=checkout_started order_id=order-5 amount=25
20:13:11.040 INFO  service=payment  trace_id=ae5073b879b7 event=payment_received order_id=order-5 amount=25
20:13:12.038 INFO  service=payment  trace_id=54645899e64e event=payment_done payment_id=pay_c869225b latency_ms=2000.3
20:13:12.042 ERROR service=checkout trace_id=ae5073b879b7 event=checkout_failed reason=payment_timeout latency_ms=1002.1
20:13:12.042 >>>>> CLIENT   order-5 -> HTTP 504 failed trace_id=ae5073b879b7 latency=1002.1ms reason=payment_timeout
20:13:12.043 INFO  service=checkout trace_id=cd68e19aae46 event=checkout_started order_id=order-6 amount=26
20:13:12.043 INFO  service=payment  trace_id=cd68e19aae46 event=payment_received order_id=order-6 amount=26
20:13:13.041 INFO  service=payment  trace_id=ae5073b879b7 event=payment_done payment_id=pay_1520ff38 latency_ms=2000.2
20:13:13.044 ERROR service=checkout trace_id=cd68e19aae46 event=checkout_failed reason=payment_timeout latency_ms=1001.4
20:13:13.045 >>>>> CLIENT   order-6 -> HTTP 504 failed trace_id=cd68e19aae46 latency=1001.4ms reason=payment_timeout
20:13:14.044 INFO  service=payment  trace_id=cd68e19aae46 event=payment_done payment_id=pay_351763f4 latency_ms=2000.2
20:13:14.547 >>>>> CLIENT   checkout service still responding to /metrics: True

  CHECKOUT /metrics: {"requests_total": 6, "success_count": 3, "failure_count": 3, "error_rate": 0.5, "avg_latency_ms": 502.2, "last5_error_rate": 0.6, "last5_avg_latency_ms": 601.2}
  PAYMENT  /metrics: {"requests_total": 6, "success_count": 6, "avg_latency_ms": 1000.2}
```

### Following one failed request with its trace ID

I took the trace ID from the first failed order (`54645899e64e`) and searched for it in both log files:

```
==============================================================================
 FOLLOWING FAILED TRACE 54645899e64e ACROSS BOTH SERVICES
==============================================================================

  $ grep trace_id=54645899e64e logs/checkout.log
  20:13:10.037 INFO  service=checkout trace_id=54645899e64e event=checkout_started order_id=order-4 amount=24
  20:13:11.039 ERROR service=checkout trace_id=54645899e64e event=checkout_failed reason=payment_timeout latency_ms=1001.4

  $ grep trace_id=54645899e64e logs/payment.log
  20:13:10.037 INFO  service=payment  trace_id=54645899e64e event=payment_received order_id=order-4 amount=24
  20:13:12.038 INFO  service=payment  trace_id=54645899e64e event=payment_done payment_id=pay_c869225b latency_ms=2000.3
```

This shows the whole story of that request. Checkout started it, Payment received it right
away, and Checkout gave up after 1 second. But Payment didn't actually fail. It finished the
charge about 1 second **after** Checkout had already told the customer it failed. Without the
trace ID it would be really hard to connect those two log lines. In a real system this is a
serious bug (the customer gets charged but sees an error), and it's the kind of thing you'd fix
with retries using an idempotency key, or by having Checkout check the payment status afterward.

### Test 3: Recovery

I removed the delay and sent five more orders. They all succeeded again in under 1 ms. The
overall error rate dropped from 0.5 to 0.273, and the error rate for the last 5 requests went to 0.
Recent latency went from about 600 ms back down to under 1 ms.

```
==============================================================================
 TEST 3: RECOVERY - delay removed
==============================================================================
20:13:14.548 WARN  service=payment  trace_id=- event=delay_changed delay_s=0.0
20:13:14.549 >>>>> CLIENT   removed the payment delay
20:13:14.549 INFO  service=checkout trace_id=26fad35071be event=checkout_started order_id=order-7 amount=27
20:13:14.549 INFO  service=payment  trace_id=26fad35071be event=payment_received order_id=order-7 amount=27
20:13:14.549 INFO  service=payment  trace_id=26fad35071be event=payment_done payment_id=pay_4bed047f latency_ms=0.1
20:13:14.550 INFO  service=checkout trace_id=26fad35071be event=checkout_success payment_id=pay_4bed047f latency_ms=0.6
20:13:14.550 >>>>> CLIENT   order-7 -> HTTP 200 success trace_id=26fad35071be latency=0.6ms
20:13:14.550 INFO  service=checkout trace_id=8c7f4469b9ba event=checkout_started order_id=order-8 amount=28
20:13:14.551 INFO  service=payment  trace_id=8c7f4469b9ba event=payment_received order_id=order-8 amount=28
20:13:14.551 INFO  service=payment  trace_id=8c7f4469b9ba event=payment_done payment_id=pay_52c4f41f latency_ms=0.1
20:13:14.551 INFO  service=checkout trace_id=8c7f4469b9ba event=checkout_success payment_id=pay_52c4f41f latency_ms=0.7
20:13:14.551 >>>>> CLIENT   order-8 -> HTTP 200 success trace_id=8c7f4469b9ba latency=0.7ms
20:13:14.551 INFO  service=checkout trace_id=b97f2cfd3f52 event=checkout_started order_id=order-9 amount=29
20:13:14.552 INFO  service=payment  trace_id=b97f2cfd3f52 event=payment_received order_id=order-9 amount=29
20:13:14.552 INFO  service=payment  trace_id=b97f2cfd3f52 event=payment_done payment_id=pay_f73d6f8f latency_ms=0.0
20:13:14.552 INFO  service=checkout trace_id=b97f2cfd3f52 event=checkout_success payment_id=pay_f73d6f8f latency_ms=0.6
20:13:14.552 >>>>> CLIENT   order-9 -> HTTP 200 success trace_id=b97f2cfd3f52 latency=0.6ms
20:13:14.552 INFO  service=checkout trace_id=805b62e36122 event=checkout_started order_id=order-10 amount=30
20:13:14.553 INFO  service=payment  trace_id=805b62e36122 event=payment_received order_id=order-10 amount=30
20:13:14.553 INFO  service=payment  trace_id=805b62e36122 event=payment_done payment_id=pay_1df16f58 latency_ms=0.1
20:13:14.553 INFO  service=checkout trace_id=805b62e36122 event=checkout_success payment_id=pay_1df16f58 latency_ms=0.7
20:13:14.553 >>>>> CLIENT   order-10 -> HTTP 200 success trace_id=805b62e36122 latency=0.7ms
20:13:14.554 INFO  service=checkout trace_id=a778180a1063 event=checkout_started order_id=order-11 amount=31
20:13:14.554 INFO  service=payment  trace_id=a778180a1063 event=payment_received order_id=order-11 amount=31
20:13:14.554 INFO  service=payment  trace_id=a778180a1063 event=payment_done payment_id=pay_e1b0f4f2 latency_ms=0.1
20:13:14.554 INFO  service=checkout trace_id=a778180a1063 event=checkout_success payment_id=pay_e1b0f4f2 latency_ms=0.5
20:13:14.554 >>>>> CLIENT   order-11 -> HTTP 200 success trace_id=a778180a1063 latency=0.5ms

  CHECKOUT /metrics: {"requests_total": 11, "success_count": 8, "failure_count": 3, "error_rate": 0.273, "avg_latency_ms": 274.2, "last5_error_rate": 0.0, "last5_avg_latency_ms": 0.6}
  PAYMENT  /metrics: {"requests_total": 11, "success_count": 11, "avg_latency_ms": 545.6}
```

### Metrics by phase

```
==============================================================================
 METRICS BY PHASE (checkout service)
==============================================================================
  phase                  total   ok  fail  error_rate  last5_latency_ms
  after test 1 (normal)      3    3     0         0.0               2.9
  after test 2 (delay)       6    3     3         0.5             601.2
  after test 3 (fixed)      11    8     3       0.273               0.6
```

### Summary

```
==============================================================================
 SUMMARY
==============================================================================
  [PASS] Test 1: checkouts succeed
  [PASS] Test 2: checkout detects timeout (HTTP 504)
  [PASS] Test 2: checkout keeps running after timeouts
  [PASS] Test 2: trace ID appears in both services' logs
  [PASS] Test 3: requests succeed again
  [PASS] Test 3: error rate goes down
  [PASS] Test 3: latency back to normal
```

## Reflection

Each one answers a different question when something breaks. Metrics tell you that something is
wrong and how bad it is. In my test the error rate jumped to 50% and latency went from a few
milliseconds to about a second. Logs tell you what actually happened, like Checkout logging
`payment_timeout` with the exact time it gave up. Traces connect the pieces across services: by
searching one trace ID, I could see that Payment got the request and finished it, just too late,
which showed the problem was a slow Payment service and not a crash or a network issue. Using all
three together means you can go from "something is wrong" to the exact request and the exact
service that caused it, instead of guessing.
