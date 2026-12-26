"""Combines the statistics into one report and writes it to the reports bucket."""
import json
import os

from regcommon.db import s3
from regcommon.errors import translate_aws_errors
from regcommon.util import log, now


@translate_aws_errors
def handler(event, context):
    period, sections = event["period"], event["sections"]
    generated_at = now()
    report = {
        "reportGeneratedAt": generated_at,
        "semester": period["semester"],
        "period": {"start": period["periodStart"], "end": period["periodEnd"]},
        "registrations": event["registrations"],
        "sections": sections,
        "fullSections": [f"{s['courseId']}-{s['sectionId']}" for s in sections if s["isFull"]],
    }
    if event["registrations"]["totalProcessed"] == 0:
        report["note"] = "No registration requests were processed in this period."

    # The execution start time makes the key stable: a retry overwrites its own file.
    timestamp = event["startedAt"].replace(":", "-")
    key = f"reports/{period['semester']}/{timestamp}.json"
    s3().put_object(
        Bucket=os.environ["REPORTS_BUCKET"],
        Key=key,
        Body=json.dumps(report, indent=2).encode(),
        ContentType="application/json",
    )
    log("report stored", key=key)
    return {"reportKey": key, "totalProcessed": report["registrations"]["totalProcessed"]}
