"""Does the student have outstanding tuition payments?"""
from regcommon.db import get_item
from regcommon.errors import translate_aws_errors
from regcommon.util import log, reason, simulate_failure


@translate_aws_errors
def handler(event, context):
    simulate_failure(event, "check-tuition")
    student = get_item("STUDENTS", studentId=event["studentId"])
    reasons = []
    # An unknown student is reported by check_eligibility, which runs in parallel.
    if student and student["tuitionStatus"] != "PAID":
        reasons.append(reason("OUTSTANDING_TUITION", f"Outstanding tuition: {student['outstandingAmount']} TRY"))
    log("tuition checked", registrationId=event["registrationId"], reasons=reasons)
    return {"passed": student is not None and not reasons, "reasons": reasons}
