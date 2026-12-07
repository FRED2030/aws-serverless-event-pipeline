"""End-to-end smoke test against a deployed stack. Standard library only.

    python scripts/smoke_test.py                 # reads the URL from `terraform output`
    python scripts/smoke_test.py https://abc.execute-api.eu-west-1.amazonaws.com

Checks the whole path API -> SQS -> processor -> DynamoDB -> EventBridge ->
Step Functions -> DynamoDB for three cases: approved, rejected, and failed
after retries (the "chaos-" fault injection).
"""

import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

INFRA = Path(__file__).resolve().parents[1] / "infra"


def api_url() -> str:
    if len(sys.argv) > 1:
        return sys.argv[1].rstrip("/")
    out = subprocess.run(
        ["terraform", "output", "-raw", "api_url"],  # noqa: S607
        cwd=INFRA,
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.strip().rstrip("/")


def request(method: str, url: str, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(  # noqa: S310 (URL comes from our own Terraform output)
        url, data=data, method=method, headers={"content-type": "application/json", **(headers or {})}
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def order(customer: str, price: str) -> dict:
    return {
        "customer_id": customer,
        "currency": "EUR",
        "items": [{"sku": "SMOKE-1", "quantity": 1, "unit_price": price}],
    }


def wait_for_status(base: str, order_id: str, timeout: int = 90) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, body = request("GET", f"{base}/orders/{order_id}")
        if status == 200 and body["status"] in {"APPROVED", "REJECTED", "FAILED"}:
            return body
        time.sleep(2)
    raise TimeoutError(f"order {order_id} not decided within {timeout}s")


def main() -> int:
    base = api_url()
    print(f"API: {base}")

    status, body = request("POST", f"{base}/orders", {"customer_id": ""})
    assert status == 400, f"expected 400 for an invalid order, got {status} {body}"
    print("  OK  invalid order rejected with 400")

    key = f"smoke-{uuid.uuid4()}"
    _, first = request("POST", f"{base}/orders", order("cust-smoke", "12.34"), {"Idempotency-Key": key})
    _, again = request("POST", f"{base}/orders", order("cust-smoke", "12.34"), {"Idempotency-Key": key})
    assert first["order_id"] == again["order_id"], "idempotency key did not give the same order_id"
    print("  OK  idempotency key returns the same order_id")

    cases = {
        "APPROVED": order(f"cust-{uuid.uuid4().hex[:8]}", "12.34"),
        "REJECTED": order(f"cust-{uuid.uuid4().hex[:8]}", "9999.99"),
        "FAILED": order(f"chaos-{uuid.uuid4().hex[:8]}", "1.00"),
    }
    ids = {}
    for expected, payload in cases.items():
        status, body = request("POST", f"{base}/orders", payload)
        assert status == 202, f"expected 202, got {status} {body}"
        ids[expected] = body["order_id"]
    ids["APPROVED (idempotent)"] = first["order_id"]

    for expected, order_id in ids.items():
        result = wait_for_status(base, order_id)
        want = expected.split()[0]
        assert result["status"] == want, f"{order_id}: expected {want}, got {result}"
        print(f"  OK  {expected:<22} {order_id}  reason={result.get('reason')}")

    print("Smoke test passed: API -> SQS -> Lambda -> DynamoDB -> EventBridge -> Step Functions.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
