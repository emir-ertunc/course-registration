"""T13: content of the summary report. The schedule itself is tested on AWS."""
import json


def run_report(system):
    execution = system.wait(system.start(system.reporting, {}))
    assert execution["status"] == "SUCCEEDED"
    output = json.loads(execution["output"])
    if "reportKey" not in output:
        return None
    return json.loads(system.s3.get_object(Bucket="reports", Key=output["reportKey"])["Body"].read())


def test_report_numbers(system):
    for file_name in ("T01-valid", "T02-inactive-student", "T05-full-section",
                      "T10-permanent-failure", "T02c-invalid-request"):
        system.run(f"{file_name}.json")
    report = run_report(system)
    assert report["semester"] == "2026-FALL"
    assert report["reportGeneratedAt"]
    assert report["registrations"] == {
        "totalProcessed": 3, "fullyApproved": 1, "partiallyApproved": 1, "rejected": 1,
        "technicalFailures": 1, "rejectedWithoutValidSemester": 1,
    }
    sections = {f"{s['courseId']}-{s['sectionId']}": s for s in report["sections"]}
    assert len(sections) == 12
    assert sections["SE4402-01"] == {
        "courseId": "SE4402", "sectionId": "01", "enrolled": 2, "maxCapacity": 40,
        "remaining": 38, "occupancyPercent": 5.0, "isFull": False,
    }
    assert report["fullSections"] == ["SE4475-01"]


def test_report_without_requests(system):
    report = run_report(system)
    assert report["registrations"]["totalProcessed"] == 0
    assert "note" in report
    assert len(report["sections"]) == 12


def test_no_report_when_no_semester_is_open(system):
    system.tables["Semesters"].update_item(
        Key={"semester": "2026-FALL"}, UpdateExpression="SET registrationStatus = :c",
        ExpressionAttributeValues={":c": "CLOSED"})
    assert run_report(system) is None
