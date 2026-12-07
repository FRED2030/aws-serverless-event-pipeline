import json

from conftest import http_event, valid_order
from eventflow import ingest


def call(event):
    response = ingest.handler(event, None)
    return response["statusCode"], json.loads(response["body"])


def test_post_queues_the_order_and_returns_202(cloud):
    status, body = call(http_event("POST /orders", valid_order()))
    assert status == 202
    assert body["status"] == "QUEUED"
    [queued] = cloud.queued_orders()
    assert queued["order_id"] == body["order_id"]
    assert queued["total_cents"] == 3998


def test_same_idempotency_key_gives_the_same_order_id(cloud):
    headers = {"Idempotency-Key": "checkout-123"}
    _, first = call(http_event("POST /orders", valid_order(), headers))
    _, second = call(http_event("POST /orders", valid_order(), headers))
    assert first["order_id"] == second["order_id"]


def test_invalid_order_is_400_and_not_queued(cloud):
    status, body = call(http_event("POST /orders", valid_order(currency="BTC")))
    assert status == 400
    assert "currency" in body["errors"][0]
    assert cloud.queued_orders() == []


def test_malformed_json_is_400(cloud):
    status, body = call(http_event("POST /orders", "{not json"))
    assert status == 400
    assert body["errors"] == ["body must be valid JSON"]


def test_get_returns_the_stored_order(cloud):
    cloud.table.put_item(Item={"order_id": "o-1", "status": "APPROVED", "total_cents": 100, "event_published": True})
    status, body = call(http_event("GET /orders/{order_id}", order_id="o-1"))
    assert status == 200
    assert body == {"order_id": "o-1", "status": "APPROVED", "total_cents": 100}


def test_get_unknown_order_is_404(cloud):
    status, body = call(http_event("GET /orders/{order_id}", order_id="missing"))
    assert status == 404
    assert body["status"] == "NOT_FOUND"


def test_unknown_route_is_404(cloud):
    status, _ = call(http_event("DELETE /orders"))
    assert status == 404


def test_aws_failure_is_a_clean_500(cloud, monkeypatch):
    monkeypatch.setenv("QUEUE_URL", "https://sqs.eu-west-1.amazonaws.com/123456789012/does-not-exist")
    status, body = call(http_event("POST /orders", valid_order()))
    assert status == 500
    assert body == {"errors": ["internal error"]}
