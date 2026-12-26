"""Rules that need all courses together: repeated courses, timetable conflicts, credit limit.

Courses are evaluated in the order of the request, so the student decides the priority.
A rejected course uses no credits and blocks no time slot for the courses after it.
"""
from boto3.dynamodb.conditions import Key

from regcommon.db import get_item, query_all
from regcommon.errors import translate_aws_errors
from regcommon.util import log, reason


def overlap(slots_a, slots_b):
    """Times are "HH:MM" strings. Back-to-back classes (10:30-12:20, 12:20-...) do not conflict."""
    return any(
        a["day"] == b["day"] and a["start"] < b["end"] and b["start"] < a["end"]
        for a in slots_a
        for b in slots_b
    )


def evaluate(courses, enrolments, max_credits):
    taken = [{"courseId": e["courseId"], "timetable": e["timetable"], "existing": True} for e in enrolments]
    credits = sum(e["credits"] for e in enrolments)

    for course in courses:
        if course["reasons"]:
            continue
        same = next((t for t in taken if t["courseId"] == course["courseId"]), None)
        conflict = next((t for t in taken if overlap(t["timetable"], course["timetable"])), None)
        if same and same["existing"]:
            course["reasons"].append(reason("ALREADY_ENROLLED", f"Already enrolled in {course['courseId']}"))
        elif same:
            course["reasons"].append(reason("DUPLICATE_COURSE", f"{course['courseId']} is requested more than once"))
        elif conflict:
            course["reasons"].append(reason("TIMETABLE_CONFLICT", f"Conflicts with {conflict['courseId']}"))
        elif credits + course["credits"] > max_credits:
            course["reasons"].append(reason(
                "CREDIT_LIMIT_EXCEEDED",
                f"{credits} + {course['credits']} credits exceeds the limit of {max_credits}"))
        else:
            taken.append({"courseId": course["courseId"], "timetable": course["timetable"], "existing": False})
            credits += course["credits"]
    return courses


@translate_aws_errors
def handler(event, context):
    student_id, semester = event["studentId"], event["semester"]
    courses = [
        {
            **check["course"],
            "credits": check["checks"]["section"]["credits"],
            "timetable": check["checks"]["section"]["timetable"],
            "reasons": check["checks"]["prerequisites"]["reasons"] + check["checks"]["section"]["reasons"],
        }
        for check in event["courseChecks"]
    ]

    # The version is read before the enrolments. If another request of this student is
    # committed after this line, enrol_courses sees a different version and we start again.
    schedule = get_item("ENROLMENTS", studentId=student_id, enrolmentKey=f"{semester}#VERSION")
    enrolments = query_all(
        "ENROLMENTS",
        KeyConditionExpression=Key("studentId").eq(student_id) & Key("enrolmentKey").begins_with(f"{semester}#COURSE#"),
        ConsistentRead=True,
    )
    student = get_item("STUDENTS", studentId=student_id)
    evaluate(courses, enrolments, student["maxCredits"])

    accepted = [c for c in courses if not c["reasons"]]
    log("schedule checked", registrationId=event["registrationId"], accepted=[c["courseId"] for c in accepted])
    return {
        "courses": courses,
        "acceptedCount": len(accepted),
        "scheduleVersion": schedule["version"] if schedule else 0,
    }
