# Runs the test files on AWS and writes docs/test-results.md. Resets the tables first!
import json
import time
from datetime import datetime, timezone

from checks import actual_result, consistency_errors, get_items, get_request, is_finished, load_scenarios
from common import DATA, ROOT, parser, session, stack_outputs, tables
from seed import seed

# my account can only run 10 Lambdas at the same time
BATCH_SIZE = 3

RACES = [
    ("E1", "Two students, one last place (SE4410-01)", ["E1a-last-place", "E1b-last-place"], ["REG-1101", "REG-1102"]),
    ("E2", "One student, two requests that together exceed the credit limit",
     ["E2a-credit-race", "E2b-credit-race"], ["REG-1103", "REG-1104"]),
]


def wait_until(condition, timeout, message):
    deadline = time.time() + timeout
    while not condition():
        if time.time() > deadline:
            raise TimeoutError(message)
        time.sleep(1)


def text(result):
    # {"status": "APPROVED", "items": {...}} -> "APPROVED, SE4458-01: APPROVED"
    parts = [result["status"]] + [f"{k}: {v}" for k, v in sorted(result["items"].items())]
    for key, value in result.items():
        if key == "enrolledCount":
            parts += [f"enrolledCount of {k}: {v}" for k, v in value.items()]
        elif key == "reasons":
            parts.append("reasons: " + " + ".join(value))
        elif key not in ("status", "items"):
            parts.append(f"{key}: {value}")
    return ", ".join(parts)


def main():
    p = parser("Run the test scenarios on AWS")
    p.add_argument("--wait-report", action="store_true", help="also wait for the next scheduled report (T13)")
    args = p.parse_args()
    aws = session(args)
    outputs = stack_outputs(aws, args.stack)
    db = tables(aws, outputs)
    s3 = aws.client("s3")
    started = datetime.now(timezone.utc)

    def upload(file_name):
        body = (DATA / "requests" / file_name).read_bytes()
        s3.put_object(Bucket=outputs["RequestsBucket"], Key=f"registrations/{file_name}", Body=body)

    seed(db, reset=True)
    rows, failed = [], 0

    def add_row(test_id, title, file_name, expected, actual, passed):
        nonlocal failed
        failed += not passed
        rows.append(f"| {test_id} | {title} | {file_name} | {expected} | {actual} | {'PASS' if passed else 'FAIL'} |")
        print(f"{'PASS' if passed else 'FAIL'}  {test_id}  {title}")

    scenarios = load_scenarios()
    for wave in (1, 2):  # the second wave needs the results of the first one
        current = [s for s in scenarios if s["wave"] == wave]
        for start in range(0, len(current), BATCH_SIZE):
            batch = current[start:start + BATCH_SIZE]
            for scenario in batch:
                upload(scenario["file"])
            for scenario in batch:
                wait_until(lambda: is_finished(db, scenario), 120, f"{scenario['id']} did not finish")
                actual = actual_result(db, scenario)
                add_row(scenario["id"], scenario["title"], scenario["file"],
                        text(scenario["expected"]), text(actual), actual == scenario["expected"])

    for test_id, title, files, ids in RACES:
        for name in files:
            upload(f"{name}.json")
        for registration_id in ids:
            wait_until(lambda: (get_request(db, registration_id) or {}).get("status", "PROCESSING") != "PROCESSING",
                       120, f"{registration_id} did not finish")
        statuses = sorted(get_request(db, i)["status"] for i in ids)
        actual = "; ".join(text({"status": get_request(db, i)["status"], "items": get_items(db, i)}) for i in ids)
        add_row(test_id, title, ", ".join(files), "one APPROVED, one REJECTED", actual,
                statuses == ["APPROVED", "REJECTED"])

    errors = consistency_errors(db)
    add_row("ALL", "enrolledCount = number of enrolments, nobody over a limit", "-",
            "no errors", errors or "no errors", not errors)

    if args.wait_report:
        print("Waiting for the scheduled report (up to 6 minutes)...")
        ready = datetime.now(timezone.utc)
        found = []

        def new_report():
            found[:] = [o for page in s3.get_paginator("list_objects_v2").paginate(Bucket=outputs["ReportsBucket"])
                        for o in page.get("Contents", []) if o["LastModified"] > ready]
            return bool(found)

        wait_until(new_report, 360, "No scheduled report arrived")
        report = json.loads(s3.get_object(Bucket=outputs["ReportsBucket"], Key=found[-1]["Key"])["Body"].read())
        (ROOT / "docs" / "sample-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        total = report["registrations"]["totalProcessed"]
        add_row("T13", "Scheduled report", found[-1]["Key"], "report with processed requests > 0",
                f"{total} processed, full: {', '.join(report['fullSections'])}", total > 0)

    header = [
        "# Test results on AWS", "",
        f"{started:%Y-%m-%d %H:%M} UTC, {args.region}. Created by scripts/run_scenarios.py, input files are in data/requests.", "",
        "| Test | Scenario | Input file | Expected | Actual | Result |", "|---|---|---|---|---|---|",
    ]
    (ROOT / "docs" / "test-results.md").write_text("\n".join(header + rows) + "\n", encoding="utf-8")
    print(f"\n{len(rows) - failed} passed, {failed} failed -> docs/test-results.md")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
