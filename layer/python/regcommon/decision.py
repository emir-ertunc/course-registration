from regcommon.db import REQUEST_KEY, get_item, query_all, table_name
from regcommon.util import now
from boto3.dynamodb.conditions import Key

FINAL_STATUSES = ("APPROVED", "PARTIALLY_APPROVED", "REJECTED")


def build_decision(request, courses, reasons):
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
    registrations = table_name("REGISTRATIONS")
    writes = [{
        "Update": {
            "TableName": registrations,
            "Key": {"registrationId": decision["registrationId"], "itemKey": REQUEST_KEY},
            "UpdateExpression": "SET #status = :status, processedAt = :now, reportSemester = :semester, "
                                "rejectionReasons = :reasons, notificationStatus = :pending",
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
    # returns the result if this execution already saved it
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
