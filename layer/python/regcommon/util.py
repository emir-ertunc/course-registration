import json
from datetime import datetime, timezone

from regcommon.errors import PermanentServiceError, TransientServiceError


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def reason(code, message):
    return {"code": code, "message": message}


def log(message, **fields):
    print(json.dumps({"message": message, **fields}, default=str))


def simulate_failure(event, step):
    # For T9 and T10. Example in the request file:
    #   "simulateFailure": {"step": "check-tuition", "type": "TEMPORARY", "times": 2}
    # retryCount comes from Step Functions ($$.State.RetryCount)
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
