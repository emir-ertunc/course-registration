import json

import pytest

import checks

SCENARIOS = {s["id"]: s for s in checks.load_scenarios()}
NEEDS_FIRST = {"T7b": "T7", "T11": "T1"}


@pytest.mark.parametrize("test_id", SCENARIOS)
def test_scenario(system, test_id):
    scenario = SCENARIOS[test_id]
    if test_id in NEEDS_FIRST:
        system.run(SCENARIOS[NEEDS_FIRST[test_id]]["file"])
    execution = system.run(scenario["file"])

    assert execution["status"] == ("FAILED" if test_id == "T10" else "SUCCEEDED")
    assert checks.is_finished(system.tables, scenario)
    assert checks.actual_result(system.tables, scenario) == scenario["expected"]
    assert checks.consistency_errors(system.tables) == []


def test_t9_retries_only_the_failed_operation(system):
    system.run("T09-temporary-failure.json")
    assert system.calls.count("check_tuition") == 3  # two failures and one success
    assert system.calls.count("check_eligibility") == 1
    assert system.calls.count("enrol_courses") == 1


def test_t10_permanent_failure_is_not_retried_and_can_be_sent_again(system):
    execution = system.run("T10-permanent-failure.json")
    assert execution["error"] == "PermanentServiceError"
    assert system.calls.count("enrol_courses") == 1
    assert "send_notification" not in system.calls

    # now without the error, same ID
    body = json.loads((checks.DATA / "requests" / "T10-permanent-failure.json").read_text())
    del body["simulateFailure"]
    system.s3.put_object(Bucket="requests", Key="registrations/again.json", Body=json.dumps(body))
    event = {"detail": {"bucket": {"name": "requests"}, "object": {"key": "registrations/again.json"}}}
    assert system.wait(system.start(system.registration, event))["status"] == "SUCCEEDED"
    assert system.request("REG-1010")["status"] == "APPROVED"


def test_t10b_notification_failure_does_not_repeat_the_registration(system):
    system.run("T10b-notification-failure.json")
    assert system.calls.count("enrol_courses") == 1


def test_t11_duplicate_does_not_reach_the_checks(system):
    system.run("T01-valid.json")
    before = len(system.calls)
    execution = system.run("T11-duplicate-of-T01.json")
    assert json.loads(execution["output"]) == {
        "isDuplicate": True, "originalStatus": "APPROVED", "sameContent": True}
    assert system.calls[before:] == ["validate_request", "claim_request"]


def test_missing_file_fails_the_execution(system):
    event = {"detail": {"bucket": {"name": "requests"}, "object": {"key": "registrations/missing.json"}}}
    assert system.wait(system.start(system.registration, event))["status"] == "FAILED"


def test_malformed_json_is_stored_as_rejected(system):
    system.s3.put_object(Bucket="requests", Key="registrations/bad.json", Body=b"{ not json")
    event = {"detail": {"bucket": {"name": "requests"}, "object": {"key": "registrations/bad.json"}}}
    output = json.loads(system.wait(system.start(system.registration, event))["output"])
    assert output["status"] == "REJECTED"
    assert output["registrationId"].startswith("INVALID-")
    assert system.request(output["registrationId"])["rejectionReasons"][0]["code"] == "INVALID_JSON"


def test_closed_semester(system):
    body = json.loads((checks.DATA / "requests" / "T01-valid.json").read_text())
    body["semester"] = "2026-SPRING"
    system.s3.put_object(Bucket="requests", Key="registrations/spring.json", Body=json.dumps(body))
    event = {"detail": {"bucket": {"name": "requests"}, "object": {"key": "registrations/spring.json"}}}
    system.wait(system.start(system.registration, event))
    assert system.request("REG-1001")["rejectionReasons"][0]["code"] == "SEMESTER_NOT_OPEN"
