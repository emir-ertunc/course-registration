# python scripts/deploy.py --profile emir-admin [--schedule off]
import hashlib
import io
import sys
import time
import zipfile

from botocore.exceptions import ClientError, WaiterError

from common import ROOT, parser, session, stack_outputs


def zip_folder(folder):
    # fixed date, otherwise the zip is different every time
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(folder.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                info = zipfile.ZipInfo(path.relative_to(folder).as_posix(), (2026, 1, 1, 0, 0, 0))
                info.external_attr = 0o644 << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, path.read_bytes())
    return buffer.getvalue()


def build():
    files = {f"{d.name}.zip": zip_folder(d) for d in sorted((ROOT / "lambdas").iterdir()) if d.is_dir()}
    files["layer.zip"] = zip_folder(ROOT / "layer")
    for path in (ROOT / "workflows").glob("*.asl.json"):
        files[path.name] = path.read_bytes()
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(name.encode() + files[name])
    # new folder name when the code changes, otherwise CloudFormation doesn't update
    return f"code/{digest.hexdigest()[:12]}", files


def artifact_bucket(aws, stack, region):
    account = aws.client("sts").get_caller_identity()["Account"]
    # bucket names must be unique, hash so the account ID is not visible
    bucket = f"{stack}-artifacts-{hashlib.sha256((account + region).encode()).hexdigest()[:10]}"
    s3 = aws.client("s3")
    try:
        s3.head_bucket(Bucket=bucket)
    except ClientError as error:
        if error.response["Error"]["Code"] != "404":
            raise
        options = {} if region == "us-east-1" else {"CreateBucketConfiguration": {"LocationConstraint": region}}
        s3.create_bucket(Bucket=bucket, **options)
        s3.get_waiter("bucket_exists").wait(Bucket=bucket)
    return bucket


def print_failures(cloudformation, stack):
    events = cloudformation.describe_stack_events(StackName=stack)["StackEvents"]
    for event in reversed(events):
        if event["ResourceStatus"].endswith("FAILED"):
            print(f"  {event['LogicalResourceId']}: {event.get('ResourceStatusReason', '')}")


def deploy(aws, stack, bucket, prefix, schedule_state):
    cloudformation = aws.client("cloudformation")
    try:
        status = cloudformation.describe_stacks(StackName=stack)["Stacks"][0]["StackStatus"]
    except ClientError:
        status = None
    if status == "ROLLBACK_COMPLETE":  # a failed first creation can only be deleted
        print("Deleting the failed stack of the previous attempt...")
        cloudformation.delete_stack(StackName=stack)
        cloudformation.get_waiter("stack_delete_complete").wait(StackName=stack)
        status = None
    kind = "CREATE" if status in (None, "REVIEW_IN_PROGRESS") else "UPDATE"

    # SAM templates need a change set
    name = f"deploy-{int(time.time())}"
    cloudformation.create_change_set(
        StackName=stack,
        ChangeSetName=name,
        ChangeSetType=kind,
        TemplateBody=(ROOT / "infra" / "template.yaml").read_text(encoding="utf-8"),
        Capabilities=["CAPABILITY_IAM", "CAPABILITY_AUTO_EXPAND"],
        Parameters=[
            {"ParameterKey": "ArtifactBucket", "ParameterValue": bucket},
            {"ParameterKey": "ArtifactPrefix", "ParameterValue": prefix},
            {"ParameterKey": "ScheduleState", "ParameterValue": schedule_state},
        ],
        Tags=[{"Key": "Project", "Value": "course-registration"}],
    )
    try:
        cloudformation.get_waiter("change_set_create_complete").wait(
            StackName=stack, ChangeSetName=name, WaiterConfig={"Delay": 3})
    except WaiterError:
        reason = cloudformation.describe_change_set(StackName=stack, ChangeSetName=name).get("StatusReason", "")
        cloudformation.delete_change_set(StackName=stack, ChangeSetName=name)
        if "No updates" in reason or "didn't contain changes" in reason:
            print("Nothing to update.")
            return
        sys.exit(f"Change set failed: {reason}")

    print(f"{kind} {stack} (about 2-3 minutes)...")
    cloudformation.execute_change_set(StackName=stack, ChangeSetName=name)
    waiter = "stack_create_complete" if kind == "CREATE" else "stack_update_complete"
    try:
        cloudformation.get_waiter(waiter).wait(StackName=stack, WaiterConfig={"Delay": 5, "MaxAttempts": 240})
    except WaiterError:
        print("Deployment failed:")
        print_failures(cloudformation, stack)
        sys.exit(1)


if __name__ == "__main__":
    p = parser("Deploy the course registration system")
    p.add_argument("--schedule", choices=["on", "off"], default="on", help="five-minute report schedule")
    args = p.parse_args()
    if len(args.stack) > 40:
        sys.exit("The stack name is part of a bucket name, keep it under 40 characters")
    aws = session(args)

    prefix, files = build()
    bucket = artifact_bucket(aws, args.stack, args.region)
    for name, body in files.items():
        aws.client("s3").put_object(Bucket=bucket, Key=f"{prefix}/{name}", Body=body)
    print(f"Uploaded {len(files)} files to {bucket}/{prefix}")

    deploy(aws, args.stack, bucket, prefix, "ENABLED" if args.schedule == "on" else "DISABLED")
    for key, value in sorted(stack_outputs(aws, args.stack).items()):
        print(f"  {key}: {value}")
