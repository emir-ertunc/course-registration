"""Chooses the semester and the period of the report."""
from regcommon.db import plain, table
from regcommon.errors import translate_aws_errors
from regcommon.util import log, now


@translate_aws_errors
def handler(event, context):
    # A handful of semesters, so a scan is fine here.
    semesters = plain(table("SEMESTERS").scan(ConsistentRead=True)["Items"])
    open_semesters = [s for s in semesters if s["registrationStatus"] == "OPEN"]
    if not open_semesters:
        log("no open semester, no report")
        return {"hasOpenSemester": False}
    semester = max(open_semesters, key=lambda s: s["registrationStart"])
    result = {
        "hasOpenSemester": True,
        "semester": semester["semester"],
        "periodStart": semester["registrationStart"],
        "periodEnd": now(),
    }
    log("report prepared", **result)
    return result
