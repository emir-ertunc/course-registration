"""Helpers shared by the scripts: command line options, session, stack outputs."""
import argparse
import json
from decimal import Decimal
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
TABLES = ["Students", "Semesters", "Courses", "CourseSections", "AcademicHistory", "Registrations", "Enrolments"]


def parser(description):
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--profile", help="AWS CLI profile name (default: the default profile)")
    p.add_argument("--region", default="eu-north-1")
    p.add_argument("--stack", default="course-registration")
    return p


def session(args):
    return boto3.Session(profile_name=args.profile, region_name=args.region)


def stack_outputs(aws, stack):
    description = aws.client("cloudformation").describe_stacks(StackName=stack)["Stacks"][0]
    return {o["OutputKey"]: o["OutputValue"] for o in description["Outputs"]}


def tables(aws, outputs):
    """{"Students": <Table>, ...}"""
    dynamodb = aws.resource("dynamodb")
    return {name: dynamodb.Table(outputs[f"{name}Table"]) for name in TABLES}


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"), parse_float=Decimal)
