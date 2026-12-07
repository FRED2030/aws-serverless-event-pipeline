"""Risk check, called by the Step Functions workflow for every accepted order.

A deliberately simple rule set; the point is the workflow around it (retries
for transient errors, a catch that marks the order FAILED, and a business
rejection that is a normal outcome, not an error).
"""

import os

from eventflow.log import bind, get_logger

log = get_logger("eventflow.risk")


class TransientRiskServiceError(Exception):
    """A temporary failure. The state machine retries this error with backoff."""


def _blocked_customers() -> set[str]:
    return {c.strip() for c in os.environ.get("BLOCKED_CUSTOMERS", "").split(",") if c.strip()}


def assess(order: dict) -> dict:
    limit = int(os.environ.get("RISK_LIMIT_CENTS", "500000"))
    if order["customer_id"] in _blocked_customers():
        return {"decision": "REJECT", "reason": "customer_blocked"}
    if order["total_cents"] > limit:
        return {"decision": "REJECT", "reason": "amount_over_limit"}
    return {"decision": "APPROVE", "reason": "within_limits"}


def handler(event, context):
    bind(order_id=event.get("order_id"))
    # Fault injection for demos and the README: a customer_id starting with
    # "chaos-" fails every time, so you can watch retries and the Catch path.
    if str(event.get("customer_id", "")).startswith("chaos-"):
        raise TransientRiskServiceError("injected failure for customer_id prefix 'chaos-'")
    result = assess(event)
    log.info("risk decision", extra=result)
    return result
