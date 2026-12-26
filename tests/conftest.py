# Local tests: the real workflow files and Lambda code, but DynamoDB, S3 and Step Functions are moto.
import importlib.util
import io
import json
import queue
import re
import threading
import time
import uuid
from pathlib import Path

import boto3
import pytest
import yaml
from moto import mock_aws
from moto.dynamodb.responses import DynamoHandler
from moto.stepfunctions.parser.asl.component.state.exec.state_task import lambda_eval_utils

import checks
from common import DATA, TABLES
from regcommon import db
from seed import seed

ROOT = Path(__file__).resolve().parent.parent
REGION = "eu-north-1"
ENV_NAMES = {"Students": "STUDENTS", "Semesters": "SEMESTERS", "Courses": "COURSES", "CourseSections": "SECTIONS",
             "AcademicHistory": "HISTORY", "Registrations": "REGISTRATIONS", "Enrolments": "ENROLMENTS"}


# moto waits 99999999 seconds in Parallel and Map, Windows doesn't allow that
_original_wait = threading.Event.wait
threading.Event.wait = lambda self, timeout=None: _original_wait(
    self, None if timeout is None else min(timeout, threading.TIMEOUT_MAX))


# moto is not thread safe: a cancelled transaction puts back an old copy of the whole table, and writes
# of other threads get lost. Real DynamoDB calls are atomic, so only one call at a time here.
_dynamodb_lock = threading.RLock()
_original_call = DynamoHandler.call_action


def _call_with_lock(self):
    with _dynamodb_lock:
        return _original_call(self)


DynamoHandler.call_action = _call_with_lock


# On AWS every running Lambda has its own boto3 resource. Sharing one between threads breaks queries.
_running_lambda = threading.local()
_create_lock = threading.Lock()
db.dynamodb = lambda: _running_lambda.dynamodb


class TemplateLoader(yaml.SafeLoader):
    pass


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
    def __init__(self, system):
        self.system = system

    def _run(self, name, event):
        try:
            resource = self.system.idle_resources.get_nowait()
        except queue.Empty:
            with _create_lock:
                resource = boto3.resource("dynamodb", region_name=REGION)
        _running_lambda.dynamodb = resource
        try:
            return HANDLERS[name].handler(event, None)
        finally:
            self.system.idle_resources.put(resource)

    def invoke(self, FunctionName, Payload=b"{}", **_):
        name = FunctionName.split(":")[-1]
        self.system.calls.append(name)
        response = {"StatusCode": 200}
        try:
            hook = self.system.before.get(name)
            if hook:
                hook()
            result = self._run(name, json.loads(Payload))
        except Exception as error:
            response["FunctionError"] = "Unhandled"
            result = {"errorType": type(error).__name__, "errorMessage": str(error)}
        response["Payload"] = io.BytesIO(json.dumps(result).encode())
        return response


def snake(name):
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


class System:
    def __init__(self):
        self.calls = []   # names of the invoked Lambda functions
        self.idle_resources = queue.LifoQueue()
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
        # shorter waits
        definition = definition.replace('"IntervalSeconds": 2', '"IntervalSeconds": 1')
        definition = definition.replace('"BackoffRate": 2', '"BackoffRate": 1.0')
        return self.sfn.create_state_machine(
            name=name, definition=definition, roleArn="arn:aws:iam::123456789012:role/test")["stateMachineArn"]

    def upload(self, file_name, key=None):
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

    db.s3.cache_clear()
    with mock_aws(config={"stepfunctions": {"execute_state_machine": True}}):
        app = System()
        monkeypatch.setattr(lambda_eval_utils, "boto_client_for", lambda **_: FakeLambdaClient(app))
        yield app
    db.s3.cache_clear()
