"""Builds the DynamoDB writes that store the result of a registration request."""
from regcommon.db import REQUEST_KEY, get_item, query_all, table_name
from regcommon.util import now
from boto3.dynamodb.conditions import Key

FINAL_STATUSES = ("APPROVED", "PARTIALLY_APPROVED", "REJECTED")


def build_decision(request, courses, reasons):
    """courses: [{line, courseId, sectionId, credits?, reasons: []}]"""
    approved = [c for c in courses if not c["reasons"]]
    if not approved:
        status = "REJECTED"
    elif len(approved) == len(courses):
        status = "APPROVED"
    else:
        status = "PARTIALLY_APPROVED"
    return {
        "registrationId": request["registrationId"],
        "studentId": request["studentId"],
        "semester": request["semester"],
        "status": status,
        "reasons": reasons,
        "courses": [
            {
                "line": c["line"],
                "courseId": c["courseId"],
                "sectionId": c["sectionId"],
                "status": "REJECTED" if c["reasons"] else "APPROVED",
                "reasons": c["reasons"],
            }
            for c in courses
        ],
    }


def decision_writes(decision, execution_id):
    """Transaction items: update the request, put one item per requested course."""
    registrations = table_name("REGISTRATIONS")
    writes = [{
        "Update": {
            "TableName": registrations,
            "Key": {"registrationId": decision["registrationId"], "itemKey": REQUEST_KEY},
            "UpdateExpression": "SET #status = :status, processedAt = :now, reportSemester = :semester, "
                                "rejectionReasons = :reasons, notificationStatus = :pending",
            # Only the execution that claimed the request may store its result.
            "ConditionExpression": "executionId = :execution",
            "ExpressionAttributeNames": {"#status": "status"},
            "ExpressionAttributeValues": {
                ":status": decision["status"],
                ":now": now(),
                ":semester": decision["semester"],
                ":reasons": decision["reasons"],
                ":pending": "PENDING",
                ":execution": execution_id,
            },
        }
    }]
    for course in decision["courses"]:
        writes.append({
            "Put": {
                "TableName": registrations,
                "Item": {
                    "registrationId": decision["registrationId"],
                    "itemKey": f"ITEM#{course['line']:02d}",
                    "courseId": course["courseId"],
                    "sectionId": course["sectionId"],
                    "status": course["status"],
                    "rejectionReasons": course["reasons"],
                },
            }
        })
    return writes


def load_decision(registration_id, execution_id):
    """The stored result, if this execution has already saved one (a retried Lambda call)."""
    request = get_item("REGISTRATIONS", registrationId=registration_id, itemKey=REQUEST_KEY)
    if not request or request.get("executionId") != execution_id or request["status"] not in FINAL_STATUSES:
        return None
    items = query_all(
        "REGISTRATIONS",
        KeyConditionExpression=Key("registrationId").eq(registration_id) & Key("itemKey").begins_with("ITEM#"),
        ConsistentRead=True,
    )
    return {
        "registrationId": registration_id,
        "studentId": request["studentId"],
        "semester": request["semester"],
        "status": request["status"],
        "reasons": request["rejectionReasons"],
        "courses": [
            {
                "line": int(i["itemKey"].split("#")[1]),
                "courseId": i["courseId"],
                "sectionId": i["sectionId"],
                "status": i["status"],
                "reasons": i["rejectionReasons"],
            }
            for i in items
        ],
    }
