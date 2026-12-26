from botocore.exceptions import ClientError

from regcommon.db import dynamodb, section_key, table_name
from regcommon.decision import build_decision, decision_writes, load_decision
from regcommon.errors import ConcurrentUpdateError, TransientServiceError, translate_aws_errors
from regcommon.util import log, now, reason, simulate_failure


def schedule_version_write(request, version):
    write = {
        "TableName": table_name("ENROLMENTS"),
        "Key": {"studentId": request["studentId"], "enrolmentKey": f"{request['semester']}#VERSION"},
        "UpdateExpression": "SET version = :next",
        "ConditionExpression": "version = :seen",
        "ExpressionAttributeValues": {":next": version + 1, ":seen": version},
    }
    if version == 0:  # first enrolment in this semester
        write["ConditionExpression"] = "attribute_not_exists(version)"
        write["ExpressionAttributeValues"] = {":next": 1}
    return {"Update": write}


def enrolment_write(request, course):
    return {"Put": {
        "TableName": table_name("ENROLMENTS"),
        "Item": {
            "studentId": request["studentId"],
            # no section in the key, so only one section per course
            "enrolmentKey": f"{request['semester']}#COURSE#{course['courseId']}",
            "courseId": course["courseId"],
            "sectionId": course["sectionId"],
            "credits": course["credits"],
            "timetable": course["timetable"],
            "registrationId": request["registrationId"],
            "enrolledAt": now(),
        },
        "ConditionExpression": "attribute_not_exists(studentId)",
    }}


def section_write(request, course):
    return {"Update": {
        "TableName": table_name("SECTIONS"),
        "Key": {
            "courseId": course["courseId"],
            "sectionKey": section_key(request["semester"], course["sectionId"]),
        },
        "UpdateExpression": "SET enrolledCount = enrolledCount + :one",
        "ConditionExpression": "enrolledCount < maxCapacity",
        "ExpressionAttributeValues": {":one": 1},
    }}


def commit(request, courses, version, execution_id):
    # everything goes into one transaction: sections, version, enrolments, result
    accepted = [c for c in courses if not c["reasons"]]
    decision = build_decision(request, courses, reasons=[])
    writes = [section_write(request, c) for c in accepted]
    if accepted:
        writes.append(schedule_version_write(request, version))
        writes += [enrolment_write(request, c) for c in accepted]
    student_writes_end = len(writes)
    writes += decision_writes(decision, execution_id)

    try:
        dynamodb().meta.client.transact_write_items(TransactItems=writes)
        return decision, []
    except ClientError as error:
        if error.response["Error"]["Code"] != "TransactionCanceledException":
            raise
        codes = [r.get("Code", "None") for r in error.response["CancellationReasons"]]

    failed = [i for i, code in enumerate(codes) if code == "ConditionalCheckFailed"]
    if not failed:
        # conflict with another transaction, can be retried
        raise TransientServiceError(f"Transaction cancelled: {codes}")
    if any(len(accepted) <= i < student_writes_end for i in failed):
        raise ConcurrentUpdateError("The student's schedule changed after it was checked")
    if any(i >= student_writes_end for i in failed):
        raise RuntimeError("The request record belongs to another execution")
    return None, [accepted[i] for i in failed]


@translate_aws_errors
def handler(event, context):
    request, execution_id = event["request"], event["executionId"]
    simulate_failure({**event, "simulateFailure": request["simulateFailure"]}, "enrol-courses")

    # retry after a successful commit
    stored = load_decision(request["registrationId"], execution_id)
    if stored:
        return stored

    courses = event["evaluation"]["courses"]
    while True:
        decision, full = commit(request, courses, event["evaluation"]["scheduleVersion"], execution_id)
        if decision:
            break
        # someone took the last place, try again without that course
        for course in full:
            course["reasons"].append(reason(
                "SECTION_FULL", f"The last place of {course['courseId']}-{course['sectionId']} was just taken"))

    log("registration committed", registrationId=request["registrationId"], status=decision["status"])
    return decision
