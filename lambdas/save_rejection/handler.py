"""Stores a request in which no course was approved. Does not touch capacity or enrolments."""
from regcommon.db import dynamodb
from regcommon.decision import build_decision, decision_writes
from regcommon.errors import TransientServiceError, translate_aws_errors
from regcommon.util import log, reason
from botocore.exceptions import ClientError


@translate_aws_errors
def handler(event, context):
    request = event["request"]
    # Reasons that concern the whole request, e.g. from the two parallel student checks.
    reasons = [r for group in event["reasonGroups"] for r in group]
    courses = [
        {**c, "reasons": c.get("reasons") or [reason("REQUEST_REJECTED", "The whole request was rejected")]}
        for c in event["courses"]
    ]
    decision = build_decision(request, courses, reasons)
    try:
        dynamodb().meta.client.transact_write_items(TransactItems=decision_writes(decision, event["executionId"]))
    except ClientError as error:
        codes = [r.get("Code") for r in error.response.get("CancellationReasons", [])]
        if codes and "ConditionalCheckFailed" not in codes:
            raise TransientServiceError(f"Transaction cancelled: {codes}") from error
        raise
    log("rejection saved", registrationId=request["registrationId"], reasons=reasons)
    return decision
