"""Compares the stored result of a scenario with the expected result (data/scenarios.json).

Used by the local tests and by run_scenarios.py, so both check exactly the same things.
"""
from collections import Counter

from boto3.dynamodb.conditions import Key

from common import DATA, load_json
from seed import scan_all

SEMESTER = "2026-FALL"


def load_scenarios():
    return load_json(DATA / "scenarios.json")


def get_request(tables, registration_id):
    return tables["Registrations"].get_item(
        Key={"registrationId": registration_id, "itemKey": "REQUEST"}, ConsistentRead=True).get("Item")


def get_items(tables, registration_id):
    """{"SE4458-01": "APPROVED" or the first rejection code}"""
    items = tables["Registrations"].query(
        KeyConditionExpression=Key("registrationId").eq(registration_id) & Key("itemKey").begins_with("ITEM#"),
        ConsistentRead=True)["Items"]
    return {
        f"{i['courseId']}-{i['sectionId']}": i["rejectionReasons"][0]["code"] if i["rejectionReasons"] else i["status"]
        for i in items
    }


def is_finished(tables, scenario):
    request = get_request(tables, scenario["registrationId"])
    if not request or request["status"] == "PROCESSING":
        return False
    if "duplicateAttempts" in scenario["expected"]:
        return request["duplicateAttempts"] >= 1
    return request["status"] == "FAILED" or request["notificationStatus"] != "PENDING"


def actual_result(tables, scenario):
    """The same fields as scenario["expected"], read from the database."""
    request = get_request(tables, scenario["registrationId"])
    actual = {"status": request["status"], "items": get_items(tables, scenario["registrationId"])}
    for field in ("notificationStatus", "duplicateAttempts", "failureError"):
        if field in scenario["expected"]:
            actual[field] = request.get(field)
    if "reasons" in scenario["expected"]:
        actual["reasons"] = [r["code"] for r in request["rejectionReasons"]]
    if "enrolledCount" in scenario["expected"]:
        actual["enrolledCount"] = {
            name: tables["CourseSections"].get_item(Key={
                "courseId": name.split("-")[0], "sectionKey": f"{SEMESTER}#{name.split('-')[1]}",
            }, ConsistentRead=True)["Item"]["enrolledCount"]
            for name in scenario["expected"]["enrolledCount"]
        }
    return actual


def consistency_errors(tables):
    """Rules that must always hold, whatever the order of the requests was."""
    errors = []
    enrolments = [e for e in scan_all(tables["Enrolments"], ConsistentRead=True) if "courseId" in e]
    per_section = Counter((e["courseId"], e["sectionId"]) for e in enrolments)
    for section in scan_all(tables["CourseSections"], ConsistentRead=True):
        name = (section["courseId"], section["sectionId"])
        if section["enrolledCount"] != per_section[name]:
            errors.append(f"{name}: enrolledCount {section['enrolledCount']}, but {per_section[name]} enrolments")
        if section["enrolledCount"] > section["maxCapacity"]:
            errors.append(f"{name}: over capacity")

    credits = Counter()
    for e in enrolments:
        credits[e["studentId"]] += e["credits"]
    for student in scan_all(tables["Students"], ConsistentRead=True):
        if credits[student["studentId"]] > student["maxCredits"]:
            errors.append(f"{student['studentId']}: over the credit limit")
    return errors
