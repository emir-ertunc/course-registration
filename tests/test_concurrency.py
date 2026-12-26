# Another request is finished exactly between the check and the enrolment.
import checks


def run_inside(system, function, file_name):
    def hook():
        system.before.pop(function)
        assert system.run(file_name)["status"] == "SUCCEEDED"
    system.before[function] = hook


def test_last_place_is_given_to_one_student(system):
    run_inside(system, "enrol_courses", "E1b-last-place.json")
    assert system.run("E1a-last-place.json")["status"] == "SUCCEEDED"
    assert system.items("REG-1102") == {"SE4410-01": "APPROVED"}
    assert system.items("REG-1101") == {"SE4410-01": "SECTION_FULL"}
    assert system.request("REG-1101")["status"] == "REJECTED"
    assert checks.consistency_errors(system.tables) == []


def test_two_requests_cannot_exceed_the_credit_limit_together(system):
    run_inside(system, "enrol_courses", "E2b-credit-race.json")
    assert system.run("E2a-credit-race.json")["status"] == "SUCCEEDED"
    assert system.calls.count("check_schedule") == 3  # E2a, E2b, and E2a again
    assert set(system.items("REG-1104").values()) == {"APPROVED"}
    assert set(system.items("REG-1103").values()) == {"CREDIT_LIMIT_EXCEEDED"}
    assert checks.consistency_errors(system.tables) == []


def test_really_parallel_requests_keep_the_data_consistent(system):
    files = ["E1a-last-place", "E1b-last-place", "E2a-credit-race", "E2b-credit-race"]
    for execution in [system.upload(f"{f}.json") for f in files]:
        assert system.wait(execution)["status"] == "SUCCEEDED"
    for pair in (("REG-1101", "REG-1102"), ("REG-1103", "REG-1104")):
        assert sorted(system.request(i)["status"] for i in pair) == ["APPROVED", "REJECTED"]
    assert checks.consistency_errors(system.tables) == []


def test_lost_response_does_not_enrol_twice(system):
    from conftest import HANDLERS
    from regcommon.errors import TransientServiceError

    original = HANDLERS["enrol_courses"].handler
    attempts = []

    def commit_then_crash(event, context):
        result = original(event, context)
        attempts.append(result)
        if len(attempts) == 1:
            raise TransientServiceError("response lost")
        return result

    HANDLERS["enrol_courses"].handler = commit_then_crash
    try:
        assert system.run("T01-valid.json")["status"] == "SUCCEEDED"
    finally:
        HANDLERS["enrol_courses"].handler = original
    assert len(attempts) == 2 and attempts[0] == attempts[1]
    assert checks.consistency_errors(system.tables) == []


def test_same_file_three_times_at_once(system):
    for execution in [system.upload("T01-valid.json", f"registrations/copy{i}.json") for i in range(3)]:
        assert system.wait(execution)["status"] == "SUCCEEDED"
    assert system.calls.count("enrol_courses") == 1
    assert system.request("REG-1001")["duplicateAttempts"] == 2
    assert checks.consistency_errors(system.tables) == []
