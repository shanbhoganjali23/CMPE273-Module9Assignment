"""
client.py - Helper for talking to the services.

  python client.py checkout [order_id] [amount]
  python client.py delay <seconds>      (0 removes the delay)
  python client.py metrics
"""

import json
import sys
import urllib.error
import urllib.request

CHECKOUT = "http://127.0.0.1:9001"
PAYMENT = "http://127.0.0.1:9002"


def call(url, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:  # 502/504 still have a JSON body
        return e.code, json.loads(e.read())


def checkout(order_id="order-1", amount=25.00):
    return call(CHECKOUT + "/checkout", "POST", {"order_id": order_id, "amount": amount})


def set_delay(seconds):
    return call(PAYMENT + "/admin/delay", "POST", {"seconds": seconds})


def metrics():
    return call(CHECKOUT + "/metrics")[1], call(PAYMENT + "/metrics")[1]


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "checkout":
        print(checkout(sys.argv[2] if len(sys.argv) > 2 else "order-1",
                       float(sys.argv[3]) if len(sys.argv) > 3 else 25.00))
    elif cmd == "delay":
        print(set_delay(float(sys.argv[2])))
    elif cmd == "metrics":
        c, p = metrics()
        print(json.dumps(c, indent=2)); print(json.dumps(p, indent=2))
    else:
        print(__doc__)
