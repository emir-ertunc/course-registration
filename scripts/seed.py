"""Fills the tables with the fictional sample data in data/seed.

python scripts/seed.py --profile emir-admin [--reset]
--reset first deletes ALL items, including earlier registrations and enrolments.
"""
from common import DATA, load_json, parser, session, stack_outputs, tables


def scan_all(table, **kwargs):
    while True:
        page = table.scan(**kwargs)
        yield from page["Items"]
        if "LastEvaluatedKey" not in page:
            return
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def clear(table):
    keys = [k["AttributeName"] for k in table.key_schema]
    with table.batch_writer() as batch:
        for item in scan_all(table, ConsistentRead=True):
            batch.delete_item(Key={k: item[k] for k in keys})


def seed(all_tables, reset=False):
    for name, table in all_tables.items():
        if reset:
            clear(table)
        path = DATA / "seed" / f"{name}.json"
        items = load_json(path) if path.exists() else []
        with table.batch_writer() as batch:
            for item in items:
                batch.put_item(Item=item)
        print(f"{name}: {len(items)} items")


if __name__ == "__main__":
    p = parser("Load the sample data")
    p.add_argument("--reset", action="store_true", help="delete all existing items first")
    args = p.parse_args()
    aws = session(args)
    seed(tables(aws, stack_outputs(aws, args.stack)), args.reset)
