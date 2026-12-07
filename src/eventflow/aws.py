"""AWS clients, created once per Lambda container and reused across invocations."""

import os
from functools import cache

import boto3


@cache
def sqs():
    return boto3.client("sqs")


@cache
def events():
    return boto3.client("events")


@cache
def table():
    return boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])


_CACHED = (sqs, events, table)


def reset() -> None:
    """Drop cached clients (tests create fresh mocked ones)."""
    for fn in _CACHED:
        fn.cache_clear()
