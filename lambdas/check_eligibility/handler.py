"""May this student register in this semester? (student status + registration period)"""
from regcommon.db import get_item
from regcommon.errors import translate_aws_errors
from regcommon.util import log, reason


@translate_aws_errors
def handler(event, context):
    reasons = []
    student = get_item("STUDENTS", studentId=event["studentId"])
    if not student:
        reasons.append(reason("STUDENT_NOT_FOUND", f"Student {event['studentId']} does not exist"))
    elif student["status"] != "ACTIVE":
        reasons.append(reason("STUDENT_NOT_ELIGIBLE", f"Student status is {student['status']}"))

    semester = get_item("SEMESTERS", semester=event["semester"])
    if not semester or semester["registrationStatus"] != "OPEN":
        reasons.append(reason("SEMESTER_NOT_OPEN", f"Registration for {event['semester']} is not open"))

    log("eligibility checked", registrationId=event["registrationId"], reasons=reasons)
    return {"passed": not reasons, "reasons": reasons}
