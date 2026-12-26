import hashlib
import json
import re

from regcommon.db import UNKNOWN_SEMESTER, s3
from regcommon.errors import translate_aws_errors
from regcommon.util import log, reason

MAX_FILE_BYTES = 64 * 1024  # workflow state is limited to 256 KB
MAX_COURSES = 10

REGISTRATION_ID = re.compile(r"REG-[A-Za-z0-9-]{1,40}")
STUDENT_ID = re.compile(r"STU-[0-9]{1,10}")
SEMESTER = re.compile(r"[0-9]{4}-(FALL|SPRING|SUMMER)")
COURSE_ID = re.compile(r"[A-Z]{2,5}[0-9]{3,4}")
SECTION_ID = re.compile(r"[0-9]{2}")


def matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def not_json(value):
    raise ValueError(f"{value} is not allowed in JSON")


def parse(body):
    if len(body) > MAX_FILE_BYTES:
        return {}, [reason("FILE_TOO_LARGE", f"The file is larger than {MAX_FILE_BYTES} bytes")]
    try:
        document = json.loads(body.decode("utf-8-sig"), parse_constant=not_json)  # Python accepts NaN
    except (ValueError, RecursionError):  # RecursionError: thousands of nested [
        return {}, [reason("INVALID_JSON", "The file is not valid JSON")]
    if not isinstance(document, dict):
        return {}, [reason("INVALID_JSON", "The file must contain one JSON object")]
    return document, []


def check_fields(document):
    errors = []
    if not matches(REGISTRATION_ID, document.get("registrationId")):
        errors.append(reason("INVALID_REGISTRATION_ID", "registrationId must look like REG-1001"))
    if not matches(STUDENT_ID, document.get("studentId")):
        errors.append(reason("INVALID_STUDENT_ID", "studentId must look like STU-101"))
    if not matches(SEMESTER, document.get("semester")):
        errors.append(reason("INVALID_SEMESTER", "semester must look like 2026-FALL"))

    courses = document.get("courses")
    if not isinstance(courses, list) or not 1 <= len(courses) <= MAX_COURSES:
        errors.append(reason("INVALID_COURSES", f"courses must be a list of 1 to {MAX_COURSES} courses"))
        return errors, []

    valid_courses = []
    for line, course in enumerate(courses, start=1):
        if (
            isinstance(course, dict)
            and matches(COURSE_ID, course.get("courseId"))
            and matches(SECTION_ID, course.get("sectionId"))
        ):
            valid_courses.append({"line": line, "courseId": course["courseId"], "sectionId": course["sectionId"]})
        else:
            errors.append(reason("INVALID_COURSE", f"Course {line} needs a courseId and a two-digit sectionId"))
    return errors, valid_courses


@translate_aws_errors
def handler(event, context):
    bucket, key = event["bucket"], event["key"]
    body = s3().get_object(Bucket=bucket, Key=key)["Body"].read(MAX_FILE_BYTES + 1)
    content_hash = hashlib.sha256(body).hexdigest()

    document, errors = parse(body)
    courses = []
    if not errors:
        errors, courses = check_fields(document)

    # no usable ID in the file, make one so it can still be saved
    registration_id = document.get("registrationId")
    if not matches(REGISTRATION_ID, registration_id):
        registration_id = "INVALID-" + hashlib.sha256(f"{key}{content_hash}".encode()).hexdigest()[:12]

    fault = document.get("simulateFailure")
    result = {
        "registrationId": registration_id,
        "studentId": document["studentId"] if matches(STUDENT_ID, document.get("studentId")) else "UNKNOWN",
        "semester": document["semester"] if matches(SEMESTER, document.get("semester")) else UNKNOWN_SEMESTER,
        "courses": courses,
        "valid": not errors,
        "errors": errors,
        "contentHash": content_hash,
        "sourceKey": key,
        "simulateFailure": fault if isinstance(fault, dict) else None,
    }
    log("request validated", registrationId=registration_id, valid=not errors, errors=errors)
    return result
