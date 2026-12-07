import json

import pytest

from conftest import valid_order
from eventflow import aws, processor
from eventflow.orders import parse_order


def sqs_event(*bodies):
    return {
        "Records": [
            {"messageId": f"m-{i}", "body": b if isinstance(b, str) else json.dumps(b)} for i, b in enumerate(bodies)
        ]
    }


@pytest.fixture
def order():
    return parse_order(valid_order(), "order-1")


def test_order_is_stored_and_event_published(cloud, order):
    result = processor.handler(sqs_event(order), None)
    assert result == {"batchItemFailures": []}

    item = cloud.table.get_item(Key={"order_id": "order-1"})["Item"]
    assert item["status"] == "ACCEPTED"
    assert item["event_published"] is True

    [event] = cloud.published_events()
    assert event["source"] == "eventflow.orders"
    assert event["detail-type"] == "OrderAccepted"
    assert event["detail"]["order_id"] == "order-1"


def test_duplicate_delivery_is_ignored(cloud, order):
    processor.handler(sqs_event(order), None)
    cloud.published_events()
    cloud.table.update_item(
        Key={"order_id": "order-1"},
        UpdateExpression="SET #s = :s",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":s": "APPROVED"},
    )

    assert processor.handler(sqs_event(order), None) == {"batchItemFailures": []}
    assert cloud.published_events() == []  # no second event
    assert cloud.table.get_item(Key={"order_id": "order-1"})["Item"]["status"] == "APPROVED"  # not overwritten


def test_crash_after_store_still_publishes_on_retry(cloud, order, monkeypatch):
    real_events = aws.events()

    class Broken:
        def put_events(self, **_):
            raise ConnectionError("EventBridge unreachable")

    monkeypatch.setattr(aws, "events", lambda: Broken())
    assert processor.handler(sqs_event(order), None) == {"batchItemFailures": [{"itemIdentifier": "m-0"}]}
    assert cloud.table.get_item(Key={"order_id": "order-1"})["Item"]["event_published"] is False

    monkeypatch.setattr(aws, "events", lambda: real_events)
    assert processor.handler(sqs_event(order), None) == {"batchItemFailures": []}
    assert len(cloud.published_events()) == 1


def test_one_bad_record_does_not_fail_the_batch(cloud, order):
    other = parse_order(valid_order(), "order-2")
    result = processor.handler(sqs_event(order, "{broken json", other), None)
    assert result == {"batchItemFailures": [{"itemIdentifier": "m-1"}]}
    assert {e["detail"]["order_id"] for e in cloud.published_events()} == {"order-1", "order-2"}


def test_rejected_event_is_retried(cloud, order, monkeypatch):
    class Rejecting:
        def put_events(self, **_):
            return {"FailedEntryCount": 1, "Entries": [{"ErrorCode": "InternalFailure"}]}

    monkeypatch.setattr(aws, "events", lambda: Rejecting())
    assert processor.handler(sqs_event(order), None)["batchItemFailures"] == [{"itemIdentifier": "m-0"}]
