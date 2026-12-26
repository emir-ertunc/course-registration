"""Keeps the template, the workflow files and the event files consistent."""
import json
import re

import pytest

from conftest import ROOT, load_template

RESOURCES = load_template()["Resources"]


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def states(definition):
    for name, state in definition["States"].items():
        yield name, state
        for branch in state.get("Branches", []):
            yield from states(branch)
        if "ItemProcessor" in state:
            yield from states(state["ItemProcessor"])


@pytest.mark.parametrize("name, resource", [
    ("registration", "RegistrationWorkflow"), ("reporting", "ReportingWorkflow")])
def test_every_placeholder_is_substituted(name, resource):
    used = set(re.findall(r"\$\{(\w+)\}", read(f"workflows/{name}-workflow.asl.json")))
    assert used == set(RESOURCES[resource]["Properties"]["DefinitionSubstitutions"])


def test_required_state_types_and_error_handling():
    all_states = dict(states(json.loads(read("workflows/registration-workflow.asl.json"))))
    assert {"Task", "Choice", "Parallel", "Map", "Succeed", "Fail"} <= {s["Type"] for s in all_states.values()}
    assert all("Retry" in s for s in all_states.values() if s["Type"] == "Task")


def test_every_function_has_code():
    functions = {r["Properties"]["CodeUri"]["Key"].split("/")[-1][:-4]
                 for r in RESOURCES.values() if r["Type"] == "AWS::Serverless::Function"}
    assert functions == {d.name for d in (ROOT / "lambdas").iterdir() if d.is_dir()}


def test_event_rule_file_matches_the_template():
    pattern = json.loads(read("events/registration-rule.json").replace("${RequestsBucket}", "!Ref RequestsBucket"))
    assert RESOURCES["RegistrationUploadedRule"]["Properties"]["EventPattern"] == pattern


def test_schedule_file_matches_the_template():
    schedule = json.loads(read("events/report-schedule.json"))
    actual = RESOURCES["ReportSchedule"]["Properties"]
    for key in ("ScheduleExpression", "FlexibleTimeWindow"):
        assert actual[key] == schedule[key]
    assert actual["Target"]["RetryPolicy"] == schedule["Target"]["RetryPolicy"]


def test_only_the_requests_bucket_sends_events():
    assert "NotificationConfiguration" in RESOURCES["RequestsBucket"]["Properties"]
    assert "NotificationConfiguration" not in RESOURCES["ReportsBucket"]["Properties"]
