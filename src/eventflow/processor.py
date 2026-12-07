"""SQS consumer: store each order once, then publish an OrderAccepted event.

Delivery is at-least-once at every hop, so this handler is idempotent:

* The first write uses a condition (`attribute_not_exists`), so a redelivered
  or duplicate message never creates a second order.
* `event_published` is set only after EventBridge accepted the event. If the
  function crashes between the two calls, the retry sees the flag still false
  and publishes again instead of losing the event.

Failed records are reported individually (ReportBatchItemFailures), so one bad
message does not make SQS redeliver the whole batch. After `maxReceiveCount`
attempts a message moves to the dead-letter queue.
"""

import json
import os

from botocore.exceptions import ClientError

from eventflow import aws
from eventflow.log import bind, get_logger

log = get_logger("eventflow.processor")

EVENT_SOURCE = "eventflow.orders"
EVENT_TYPE = "OrderAccepted"


def _store(order: dict) -> bool:
    """Write the order. Returns True when its event still has to be published."""
    table = aws.table()
    try:
        table.put_item(
            Item={**order, "status": "ACCEPTED", "event_published": False},
            ConditionExpression="attribute_not_exists(order_id)",
        )
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
    existing = table.get_item(Key={"order_id": order["order_id"]}, ConsistentRead=True)["Item"]
    return not existing.get("event_published", False)


def _publish(order: dict) -> None:
    result = aws.events().put_events(
        Entries=[
            {
                "Source": EVENT_SOURCE,
                "DetailType": EVENT_TYPE,
                "Detail": json.dumps(order),
                "EventBusName": os.environ["EVENT_BUS_NAME"],
            }
        ]
    )
    if result.get("FailedEntryCount"):
        raise RuntimeError(f"EventBridge rejected the event: {result['Entries'][0]}")
    aws.table().update_item(
        Key={"order_id": order["order_id"]},
        UpdateExpression="SET event_published = :t",
        ExpressionAttributeValues={":t": True},
    )


def process(order: dict) -> None:
    if _store(order):
        _publish(order)
        log.info("order accepted and event published")
    else:
        log.info("duplicate delivery ignored")


def handler(event, context):
    failures = []
    for record in event["Records"]:
        bind(message_id=record["messageId"])
        try:
            order = json.loads(record["body"])
            bind(message_id=record["messageId"], order_id=order["order_id"])
            process(order)
        except Exception:
            log.exception("record failed, SQS will retry it")
            failures.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failures}
