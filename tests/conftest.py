"""Shared fixtures: a mocked AWS account (moto) with the same resources Terraform creates."""

import json
import os
import sys
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from eventflow import aws

REGION = "eu-west-1"
TABLE = "eventflow-test-orders"
BUS = "eventflow-test"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for key, value in {
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_SESSION_TOKEN": "testing",
        "AWS_DEFAULT_REGION": REGION,
        "TABLE_NAME": TABLE,
        "EVENT_BUS_NAME": BUS,
        "RISK_LIMIT_CENTS": "500000",
        "BLOCKED_CUSTOMERS": "cust-blocked",
    }.items():
        monkeypatch.setenv(key, value)
    aws.reset()
    yield
    aws.reset()


class Cloud:
    """The mocked resources, plus helpers to read what the code did to them."""

    def __init__(self):
        sqs = boto3.client("sqs", region_name=REGION)
        self.sqs = sqs
        self.queue_url = sqs.create_queue(QueueName="eventflow-test-orders")["QueueUrl"]
        os.environ["QUEUE_URL"] = self.queue_url

        ddb = boto3.resource("dynamodb", region_name=REGION)
        self.table = ddb.create_table(
            TableName=TABLE,
            KeySchema=[{"AttributeName": "order_id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "order_id", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )

        # Capture every event on the bus in a queue, so tests can assert on it.
        events = boto3.client("events", region_name=REGION)
        events.create_event_bus(Name=BUS)
        self.capture_url = sqs.create_queue(QueueName="captured-events")["QueueUrl"]
        capture_arn = sqs.get_queue_attributes(QueueUrl=self.capture_url, AttributeNames=["QueueArn"])["Attributes"][
            "QueueArn"
        ]
        events.put_rule(Name="capture", EventBusName=BUS, EventPattern=json.dumps({"source": ["eventflow.orders"]}))
        events.put_targets(Rule="capture", EventBusName=BUS, Targets=[{"Id": "q", "Arn": capture_arn}])

    def _drain(self, url):
        msgs = self.sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10).get("Messages", [])
        return [json.loads(m["Body"]) for m in msgs]

    def queued_orders(self):
        return self._drain(self.queue_url)

    def published_events(self):
        return self._drain(self.capture_url)


@pytest.fixture
def cloud():
    with mock_aws():
        yield Cloud()


def http_event(route: str, body=None, headers=None, order_id=None) -> dict:
    """A minimal API Gateway HTTP API (payload v2) event."""
    event = {
        "routeKey": route,
        "headers": headers or {},
        "requestContext": {"requestId": "req-1"},
        "body": body if isinstance(body, str) or body is None else json.dumps(body),
    }
    if order_id:
        event["pathParameters"] = {"order_id": order_id}
    return event


def valid_order(**overrides) -> dict:
    order = {
        "customer_id": "cust-42",
        "currency": "EUR",
        "items": [{"sku": "BOOK-1", "quantity": 2, "unit_price": "19.99"}],
    }
    order.update(overrides)
    return order
