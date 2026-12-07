import pytest

from eventflow import risk


def order(customer="cust-1", total=1000):
    return {"order_id": "o-1", "customer_id": customer, "total_cents": total}


def test_normal_order_is_approved():
    assert risk.handler(order(), None) == {"decision": "APPROVE", "reason": "within_limits"}


def test_order_over_the_limit_is_rejected():
    assert risk.handler(order(total=500001), None)["reason"] == "amount_over_limit"
    assert risk.handler(order(total=500000), None)["decision"] == "APPROVE"  # limit is inclusive


def test_blocked_customer_is_rejected():
    assert risk.handler(order(customer="cust-blocked"), None)["reason"] == "customer_blocked"


def test_chaos_customer_raises_the_retryable_error():
    with pytest.raises(risk.TransientRiskServiceError):
        risk.handler(order(customer="chaos-demo"), None)
