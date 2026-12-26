"""Checks one course against the student's academic history."""
from boto3.dynamodb.conditions import Key

from regcommon.db import get_item, query_all
from regcommon.errors import translate_aws_errors
from regcommon.util import log, reason, simulate_failure


@translate_aws_errors
def handler(event, context):
    simulate_failure(event, "check-prerequisites")
    course_id = event["course"]["courseId"]
    course = get_item("COURSES", courseId=course_id)
    # An unknown course is reported by check_section, which runs in parallel.
    prerequisites = course["prerequisites"] if course else []

    history = query_all("HISTORY", KeyConditionExpression=Key("studentId").eq(event["studentId"]))
    passed_courses = {h["courseId"] for h in history if h["completionStatus"] == "PASSED"}

    reasons = []
    if course_id in passed_courses:
        reasons.append(reason("ALREADY_COMPLETED", f"{course_id} was already passed"))
    missing = [p for p in prerequisites if p not in passed_courses]
    if missing:
        reasons.append(reason("PREREQUISITE_NOT_MET", f"Missing prerequisites: {', '.join(missing)}"))
    log("prerequisites checked", registrationId=event["registrationId"], courseId=course_id, reasons=reasons)
    return {"reasons": reasons}
