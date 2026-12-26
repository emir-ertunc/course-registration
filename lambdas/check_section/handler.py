"""Does the course section exist, and does it have a free place?

This is an early check. The place is only taken in enrol_courses, which checks the
capacity again inside the transaction.
"""
from regcommon.db import get_item, section_key
from regcommon.errors import translate_aws_errors
from regcommon.util import log, reason


@translate_aws_errors
def handler(event, context):
    course_id, section_id = event["course"]["courseId"], event["course"]["sectionId"]
    course = get_item("COURSES", courseId=course_id)
    section = get_item("SECTIONS", courseId=course_id, sectionKey=section_key(event["semester"], section_id))

    reasons = []
    if not course:
        reasons.append(reason("COURSE_NOT_FOUND", f"Course {course_id} does not exist"))
    elif not section:
        reasons.append(reason("SECTION_NOT_FOUND",
                              f"{course_id} has no section {section_id} in {event['semester']}"))
    elif section["enrolledCount"] >= section["maxCapacity"]:
        reasons.append(reason("SECTION_FULL", f"{course_id}-{section_id} is full ({section['maxCapacity']} places)"))
    log("section checked", registrationId=event["registrationId"], courseId=course_id, reasons=reasons)
    return {
        "reasons": reasons,
        "credits": course["credits"] if course else 0,
        "timetable": section["timetable"] if section else [],
    }
