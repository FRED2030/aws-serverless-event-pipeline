"""API Gateway HTTP API handler (payload format 2.0).

POST /orders               validate, queue, return 202 with the order_id
GET  /orders/{order_id}    read the order's current status

The API never writes to the database itself. It only queues the order, so a
traffic spike fills the queue instead of overloading DynamoDB or the workflow.
"""

import json
import os
from decimal import Decimal

from eventflow import aws
from eventflow.log import bind, get_logger
from eventflow.orders import ValidationError, order_id_for, parse_order

log = get_logger("eventflow.ingest")


def _json_default(value):
    # DynamoDB returns every number as Decimal. All of ours are integers (cents).
    if isinstance(value, Decimal):
        return int(value)
    raise TypeError(f"{type(value).__name__} is not JSON serializable")


def _response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json"},
        "body": json.dumps(body, default=_json_default),
    }


def create_order(event: dict) -> dict:
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    try:
        payload = json.loads(event.get("body") or "")
    except json.JSONDecodeError:
        return _response(400, {"errors": ["body must be valid JSON"]})

    order_id = order_id_for(headers.get("idempotency-key"))
    bind(request_id=event["requestContext"]["requestId"], order_id=order_id)
    try:
        order = parse_order(payload, order_id)
    except ValidationError as e:
        log.info("order rejected by validation", extra={"errors": e.errors})
        return _response(400, {"errors": e.errors})

    aws.sqs().send_message(QueueUrl=os.environ["QUEUE_URL"], MessageBody=json.dumps(order))
    log.info("order queued", extra={"total_cents": order["total_cents"]})
    return _response(202, {"order_id": order_id, "status": "QUEUED"})


def get_order(event: dict) -> dict:
    order_id = event["pathParameters"]["order_id"]
    bind(request_id=event["requestContext"]["requestId"], order_id=order_id)
    item = aws.table().get_item(Key={"order_id": order_id}).get("Item")
    if item is None:
        # Not processed yet, or does not exist. The client should retry shortly.
        return _response(404, {"order_id": order_id, "status": "NOT_FOUND"})
    keys = ("order_id", "status", "reason", "total_cents", "currency", "received_at", "decided_at")
    return _response(200, {k: item[k] for k in keys if k in item})


ROUTES = {"POST /orders": create_order, "GET /orders/{order_id}": get_order}


def handler(event, context):
    route = ROUTES.get(event.get("routeKey"))
    if route is None:
        return _response(404, {"errors": ["no such route"]})
    try:
        return route(event)
    except Exception:
        log.exception("unhandled error")
        return _response(500, {"errors": ["internal error"]})
