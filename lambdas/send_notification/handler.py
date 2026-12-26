"""Simulated student notification: the message is stored and logged instead of e-mailed."""
from regcommon.db import NOTIFICATION_KEY, REQUEST_KEY, get_item, table
from regcommon.errors import translate_aws_errors
from regcommon.util import log, now, simulate_failure


def build_message(decision, name):
    lines = [f"Dear {name}, your registration {decision['registrationId']} "
             f"for {decision['semester']} is {decision['status']}."]
    lines += [f"- {r['message']}" for r in decision["reasons"]]
    for course in decision["courses"]:
        line = f"- {course['courseId']}-{course['sectionId']}: {course['status']}"
        if course["reasons"]:
            line += " (" + "; ".join(r["message"] for r in course["reasons"]) + ")"
        lines.append(line)
    return "\n".join(lines)


@translate_aws_errors
def handler(event, context):
    simulate_failure(event, "send-notification")
    decision = event["decision"]
    student = get_item("STUDENTS", studentId=decision["studentId"])
    message = build_message(decision, student["name"] if student else "student")

    registrations = table("REGISTRATIONS")
    registrations.put_item(Item={
        "registrationId": decision["registrationId"],
        "itemKey": NOTIFICATION_KEY,
        "studentId": decision["studentId"],
        "text": message,
        "sentAt": now(),
    })
    registrations.update_item(
        Key={"registrationId": decision["registrationId"], "itemKey": REQUEST_KEY},
        UpdateExpression="SET notificationStatus = :sent",
        ExpressionAttributeValues={":sent": "SENT"},
    )
    log("notification sent", registrationId=decision["registrationId"], text=message)
    return {"notificationStatus": "SENT"}
