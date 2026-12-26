import json

import pytest

from conftest import HANDLERS

evaluate = HANDLERS["check_schedule"].evaluate
overlap = HANDLERS["check_schedule"].overlap
validate = HANDLERS["validate_request"]


def slot(day, start, end):
    return [{"day": day, "start": start, "end": end}]


def course(course_id, credits=3, timetable=None):
    return {"courseId": course_id, "credits": credits, "timetable": timetable or [], "reasons": []}


def codes(courses):
    return [c["reasons"][0]["code"] if c["reasons"] else "OK" for c in courses]


@pytest.mark.parametrize("other, expected", [
    (slot("MON", "10:00", "11:00"), True),    # inside
    (slot("MON", "08:00", "09:30"), True),    # overlaps the start
    (slot("MON", "12:00", "13:00"), False),   # back to back
    (slot("TUE", "09:00", "12:00"), False),   # other day
])
def test_overlap(other, expected):
    assert overlap(slot("MON", "09:00", "12:00"), other) is expected


def test_credit_limit_skips_to_a_smaller_course():
    assert codes(evaluate([course("A", 4), course("B", 4), course("C", 2)], [], 6)) == [
        "OK", "CREDIT_LIMIT_EXCEEDED", "OK"]


def test_exact_credit_limit_is_allowed():
    assert codes(evaluate([course("A", 3)], [course("X", 3)], 6)) == ["OK"]


def test_same_course_twice_and_already_enrolled():
    assert codes(evaluate([course("A"), course("A"), course("X")], [course("X")], 30)) == [
        "OK", "DUPLICATE_COURSE", "ALREADY_ENROLLED"]


def test_rejected_course_blocks_nothing():
    monday = slot("MON", "09:00", "12:00")
    rejected = {**course("A", 6, monday), "reasons": [{"code": "SECTION_FULL", "message": ""}]}
    assert codes(evaluate([rejected, course("B", 6, monday)], [], 6)) == ["SECTION_FULL", "OK"]


VALID = {"registrationId": "REG-1", "studentId": "STU-1", "semester": "2026-FALL",
         "courses": [{"courseId": "SE4458", "sectionId": "01"}]}


@pytest.mark.parametrize("change, code", [
    ({"registrationId": None}, "INVALID_REGISTRATION_ID"),
    ({"registrationId": 1001}, "INVALID_REGISTRATION_ID"),
    ({"studentId": "101"}, "INVALID_STUDENT_ID"),
    ({"semester": "FALL"}, "INVALID_SEMESTER"),
    ({"courses": []}, "INVALID_COURSES"),
    ({"courses": "SE4458"}, "INVALID_COURSES"),
    ({"courses": [{"courseId": "SE4458"}] * 11}, "INVALID_COURSES"),
    ({"courses": [{"courseId": "SE4458"}]}, "INVALID_COURSE"),
    ({"courses": ["SE4458"]}, "INVALID_COURSE"),
])
def test_invalid_fields(change, code):
    errors, _ = validate.check_fields({**VALID, **change})
    assert [e["code"] for e in errors] == [code]


def test_valid_request():
    assert validate.check_fields(VALID)[0] == []


@pytest.mark.parametrize("body, code", [
    (b"", "INVALID_JSON"), (b"[1]", "INVALID_JSON"), (b"\xff\xfe", "INVALID_JSON"),
    (b" " * 70000, "FILE_TOO_LARGE"),
    (b"[" * 60000, "INVALID_JSON"), (b'{"a": NaN}', "INVALID_JSON"),
])
def test_unreadable_files(body, code):
    assert validate.parse(body)[1][0]["code"] == code


def test_file_with_byte_order_mark():
    assert validate.parse(b"\xef\xbb\xbf" + json.dumps(VALID).encode())[1] == []
