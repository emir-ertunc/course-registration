"""Deletes the stack, its S3 buckets with all files, and the artifact bucket.

python scripts/teardown.py --profile emir-admin
"""
import sys

from common import parser, session, stack_outputs
from deploy import artifact_bucket

if __name__ == "__main__":
    args = parser("Delete all AWS resources of the project").parse_args()
    aws = session(args)
    outputs = stack_outputs(aws, args.stack)
    buckets = [outputs["RequestsBucket"], outputs["ReportsBucket"], artifact_bucket(aws, args.stack, args.region)]

    print(f"This deletes the stack '{args.stack}' with all tables, and these buckets with all files:")
    print("\n".join(f"  {b}" for b in buckets))
    if input("Type the stack name to continue: ") != args.stack:
        sys.exit("Cancelled, nothing was deleted.")

    s3 = aws.resource("s3")
    for name in buckets:
        s3.Bucket(name).objects.all().delete()
    cloudformation = aws.client("cloudformation")
    cloudformation.delete_stack(StackName=args.stack)
    print("Deleting the stack...")
    cloudformation.get_waiter("stack_delete_complete").wait(StackName=args.stack)
    s3.Bucket(buckets[2]).delete()
    print("Done.")
