"""Creates the request record. Only one execution can claim a registrationId."""
from botocore.exceptions import ClientError

from regcommon.db import REQUEST_KEY, get_item, table
from regcommon.errors import translate_aws_errors
from regcommon.util import log, now


@translate_aws_errors
def handler(event, context):
    request, execution_id = event["request"], event["executionId"]
    registration_id = request["registrationId"]
    try:
        table("REGISTRATIONS").put_item(
            Item={
                "registrationId": registration_id,
                "itemKey": REQUEST_KEY,
                "studentId": request["studentId"],
                "semester": request["semester"],
                "status": "PROCESSING",
                "receivedAt": now(),
                "contentHash": request["contentHash"],
                "sourceKey": request["sourceKey"],
                "executionId": execution_id,
                "duplicateAttempts": 0,
            },
            # New request, or our own retried call, or a request that failed for a
            # technical reason and was uploaded again.
            ConditionExpression="attribute_not_exists(registrationId) OR executionId = :me OR #status = :failed",
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={":me": execution_id, ":failed": "FAILED"},
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        return duplicate(registration_id, request["contentHash"])
    log("request claimed", registrationId=registration_id)
    return {"isDuplicate": False}


def duplicate(registration_id, content_hash):
    original = get_item("REGISTRATIONS", registrationId=registration_id, itemKey=REQUEST_KEY)
    table("REGISTRATIONS").update_item(
        Key={"registrationId": registration_id, "itemKey": REQUEST_KEY},
        UpdateExpression="SET lastDuplicateAt = :now ADD duplicateAttempts :one",
        ExpressionAttributeValues={":now": now(), ":one": 1},
    )
    result = {
        "isDuplicate": True,
        "originalStatus": original["status"],
        # False means the ID was reused for a different request.
        "sameContent": original["contentHash"] == content_hash,
    }
    log("duplicate request ignored", registrationId=registration_id, **result)
    return result
