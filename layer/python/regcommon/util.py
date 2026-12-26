import json
from datetime import datetime, timezone

from regcommon.errors import PermanentServiceError, TransientServiceError


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def reason(code, message):
    return {"code": code, "message": message}


def log(message, **fields):
    """One JSON object per line, easy to filter in CloudWatch Logs Insights."""
    print(json.dumps({"message": message, **fields}, default=str))


def simulate_failure(event, step):
    """Fault injection for test scenarios T9 and T10.

    A request file may contain
      "simulateFailure": {"step": "check-tuition", "type": "TEMPORARY", "times": 2}
    TEMPORARY fails for the first `times` attempts. The attempt number comes from the
    Step Functions context object ($$.State.RetryCount), so nothing has to be stored.
    """
    fault = event.get("simulateFailure")
    if not fault or fault.get("step") != step:
        return
    attempt = event.get("retryCount", 0)
    if fault.get("type") == "PERMANENT":
        log("simulated permanent failure", step=step)
        raise PermanentServiceError(f"Simulated permanent failure in {step}")
    if attempt < fault.get("times", 1):
        log("simulated temporary failure", step=step, attempt=attempt)
        raise TransientServiceError(f"Simulated temporary failure in {step} (attempt {attempt + 1})")
