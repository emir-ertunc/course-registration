"""Runs the real workflow definitions and the real Lambda code on this computer.

moto simulates DynamoDB, S3 and Step Functions (including Retry, Catch, Map, Parallel).
Tables come from infra/template.yaml, so the tests use the same keys and indexes as AWS.
"""
import importlib.util
import io
import json
import re
import threading
import time
import uuid
from pathlib import Path

import boto3
import pytest
import yaml
from moto import mock_aws
from moto.stepfunctions.parser.asl.component.state.exec.state_task import lambda_eval_utils

import checks
from common import DATA, TABLES
from seed import seed

ROOT = Path(__file__).resolve().parent.parent
REGION = "eu-north-1"
ENV_NAMES = {"Students": "STUDENTS", "Semesters": "SEMESTERS", "Courses": "COURSES", "CourseSections": "SECTIONS",
             "AcademicHistory": "HISTORY", "Registrations": "REGISTRATIONS", "Enrolments": "ENROLMENTS"}


# moto waits up to 99999999 seconds for Parallel and Map, more than Windows allows.
_original_wait = threading.Event.wait
threading.Event.wait = lambda self, timeout=None: _original_wait(
    self, None if timeout is None else min(timeout, threading.TIMEOUT_MAX))


class TemplateLoader(yaml.SafeLoader):
    """Reads CloudFormation tags such as !Ref and !GetAtt as plain values."""


def _tag(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        return f"!{suffix} {node.value}"
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    return loader.construct_mapping(node, deep=True)


TemplateLoader.add_multi_constructor("!", _tag)


def load_template():
    return yaml.load((ROOT / "infra" / "template.yaml").read_text(encoding="utf-8"), TemplateLoader)


def load_handler(name):
    spec = importlib.util.spec_from_file_location(f"{name}_handler", ROOT / "lambdas" / name / "handler.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HANDLERS = {d.name: load_handler(d.name) for d in (ROOT / "lambdas").iterdir() if d.is_dir()}


class FakeLambdaClient:
    """Calls the handler directly and reports errors in the same format as AWS Lambda."""

    def __init__(self, system):
        self.system = system

    def invoke(self, FunctionName, Payload=b"{}", **_):
        name = FunctionName.split(":")[-1]
        self.system.calls.append(name)
        response = {"StatusCode": 200}
        try:
            hook = self.system.before.get(name)
            if hook:
                hook()
            result = HANDLERS[name].handler(json.loads(Payload), None)
        except Exception as error:
            response["FunctionError"] = "Unhandled"
            result = {"errorType": type(error).__name__, "errorMessage": str(error)}
        response["Payload"] = io.BytesIO(json.dumps(result).encode())
        return response


def snake(name):
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


class System:
    """The whole application, started the same way as by EventBridge."""

    def __init__(self):
        self.calls = []   # names of the invoked Lambda functions
        self.before = {}  # {function name: callable}, used to create race conditions
        self.s3 = boto3.client("s3", region_name=REGION)
        self.sfn = boto3.client("stepfunctions", region_name=REGION)
        dynamodb = boto3.resource("dynamodb", region_name=REGION)
        for bucket in ("requests", "reports"):
            self.s3.create_bucket(Bucket=bucket, CreateBucketConfiguration={"LocationConstraint": REGION})
        resources = load_template()["Resources"]
        for name in TABLES:
            dynamodb.create_table(TableName=name, **resources[name]["Properties"])
        self.tables = {name: dynamodb.Table(name) for name in TABLES}
        seed(self.tables)
        self.registration = self._create_workflow("registration")
        self.reporting = self._create_workflow("reporting")

    def _create_workflow(self, name):
        definition = (ROOT / "workflows" / f"{name}-workflow.asl.json").read_text(encoding="utf-8")
        definition = definition.replace("${RegistrationsTable}", "Registrations")
        definition = re.sub(r"\$\{(\w+)Arn\}",
                            lambda m: f"arn:aws:lambda:{REGION}:123456789012:function:{snake(m[1])}", definition)
        # Same retries, but without the long waiting times.
        definition = definition.replace('"IntervalSeconds": 2', '"IntervalSeconds": 1')
        definition = definition.replace('"BackoffRate": 2', '"BackoffRate": 1.0')
        return self.sfn.create_state_machine(
            name=name, definition=definition, roleArn="arn:aws:iam::123456789012:role/test")["stateMachineArn"]

    def upload(self, file_name, key=None):
        """Put the file into S3 and start the workflow with the event EventBridge would send."""
        key = key or f"registrations/{file_name}"
        self.s3.put_object(Bucket="requests", Key=key, Body=(DATA / "requests" / file_name).read_bytes())
        return self.start(self.registration, {"detail": {"bucket": {"name": "requests"}, "object": {"key": key}}})

    def start(self, workflow, event):
        return self.sfn.start_execution(
            stateMachineArn=workflow, name=str(uuid.uuid4()), input=json.dumps(event))["executionArn"]

    def wait(self, execution, timeout=40):
        deadline = time.time() + timeout
        while time.time() < deadline:
            result = self.sfn.describe_execution(executionArn=execution)
            if result["status"] != "RUNNING":
                return result
            time.sleep(0.05)
        raise TimeoutError(execution)

    def run(self, file_name, key=None):
        return self.wait(self.upload(file_name, key))

    def request(self, registration_id):
        return checks.get_request(self.tables, registration_id)

    def items(self, registration_id):
        return checks.get_items(self.tables, registration_id)


@pytest.fixture
def system(monkeypatch):
    for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.setenv(key, "testing")  # never use real credentials in tests
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)
    monkeypatch.setenv("REPORTS_BUCKET", "reports")
    for table, env in ENV_NAMES.items():
        monkeypatch.setenv(f"{env}_TABLE", table)

    from regcommon import db
    db.dynamodb.cache_clear()
    db.s3.cache_clear()
    with mock_aws(config={"stepfunctions": {"execute_state_machine": True}}):
        app = System()
        monkeypatch.setattr(lambda_eval_utils, "boto_client_for", lambda **_: FakeLambdaClient(app))
        yield app
    db.dynamodb.cache_clear()
    db.s3.cache_clear()
