"""Occupancy of every course section in the semester."""
from boto3.dynamodb.conditions import Key

from regcommon.db import query_all
from regcommon.errors import translate_aws_errors


@translate_aws_errors
def handler(event, context):
    sections = query_all(
        "SECTIONS",
        IndexName="semester-index",
        KeyConditionExpression=Key("semester").eq(event["semester"]),
    )
    result = []
    for section in sorted(sections, key=lambda s: (s["courseId"], s["sectionId"])):
        enrolled, capacity = section["enrolledCount"], section["maxCapacity"]
        result.append({
            "courseId": section["courseId"],
            "sectionId": section["sectionId"],
            "enrolled": enrolled,
            "maxCapacity": capacity,
            "remaining": capacity - enrolled,
            "occupancyPercent": round(100 * enrolled / capacity, 1) if capacity else 100.0,
            "isFull": enrolled >= capacity,
        })
    return result
