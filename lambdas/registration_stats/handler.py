"""Counts the processed registration requests of the period."""
from collections import Counter

from boto3.dynamodb.conditions import Key

from regcommon.db import UNKNOWN_SEMESTER, query_all
from regcommon.errors import translate_aws_errors


def count(semester, start, end):
    requests = query_all(
        "REGISTRATIONS",
        IndexName="semester-index",
        KeyConditionExpression=Key("reportSemester").eq(semester) & Key("processedAt").between(start, end),
    )
    return Counter(r["status"] for r in requests)


@translate_aws_errors
def handler(event, context):
    start, end = event["periodStart"], event["periodEnd"]
    statuses = count(event["semester"], start, end)
    # Files without a valid semester belong to no semester. They are shown separately.
    unassigned = count(UNKNOWN_SEMESTER, start, end)
    return {
        "totalProcessed": statuses["APPROVED"] + statuses["PARTIALLY_APPROVED"] + statuses["REJECTED"],
        "fullyApproved": statuses["APPROVED"],
        "partiallyApproved": statuses["PARTIALLY_APPROVED"],
        "rejected": statuses["REJECTED"],
        "technicalFailures": statuses["FAILED"],
        "rejectedWithoutValidSemester": unassigned["REJECTED"],
    }
