import functools
import os
from decimal import Decimal

import boto3
from botocore.config import Config

# must be shorter than the Lambda timeout (10 s)
AWS_CONFIG = Config(connect_timeout=2, read_timeout=4, retries={"max_attempts": 2, "mode": "standard"})

REQUEST_KEY = "REQUEST"            # sort key of the request itself
NOTIFICATION_KEY = "NOTIFICATION"  # sort key of the simulated notification
UNKNOWN_SEMESTER = "UNKNOWN"


@functools.lru_cache(maxsize=None)
def dynamodb():
    return boto3.resource("dynamodb", config=AWS_CONFIG)


@functools.lru_cache(maxsize=None)
def s3():
    return boto3.client("s3", config=AWS_CONFIG)


def table_name(name):
    return os.environ[f"{name}_TABLE"]


def table(name):
    return dynamodb().Table(table_name(name))


def query_all(name, **kwargs):
    # one response is max 1 MB, so read all pages
    items = []
    while True:
        page = table(name).query(**kwargs)
        items.extend(page["Items"])
        if "LastEvaluatedKey" not in page:
            return plain(items)
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def get_item(name, **key):
    item = table(name).get_item(Key=key, ConsistentRead=True).get("Item")
    return plain(item) if item else None


def plain(value):
    # DynamoDB gives Decimal, json can't handle it
    if isinstance(value, list):
        return [plain(v) for v in value]
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def section_key(semester, section_id):
    return f"{semester}#{section_id}"
