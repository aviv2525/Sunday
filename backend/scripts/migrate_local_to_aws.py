"""One-time data migration: copies every item from each DynamoDB Local table
into the corresponding real AWS DynamoDB table (matched 1:1 by name against
scripts/create_tables.py's TABLE_DEFINITIONS). Read-only against the local
source -- never deletes or modifies local data, and never touches any AWS
table outside this project's own 15 (other tables in the account are never
listed, let alone written to).

Both endpoints are constructed explicitly in this script rather than via
services/dynamo_client.get_dynamodb_resource(), since that module resolves
to whichever single target the current .env's DYNAMODB_ENDPOINT_URL points
at -- this script needs both endpoints at once regardless of that setting.

Safe to re-run: every write is a plain put_item (via batch_writer), so
re-running after a partial failure just re-writes the same items already
copied -- last-write-wins on each item's key, never duplicated.

Usage:
    cd backend && python scripts/migrate_local_to_aws.py [--dry-run] [--table TABLE ...]
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import boto3  # noqa: E402

from scripts.create_tables import TABLE_DEFINITIONS  # noqa: E402
from services.dynamo_client import AWS_REGION  # noqa: E402

LOCAL_ENDPOINT_URL_DEFAULT = "http://127.0.0.1:8000"

ALL_TABLE_NAMES = [definition["TableName"] for definition in TABLE_DEFINITIONS]


def _local_resource(endpoint_url):
    return boto3.resource(
        "dynamodb",
        region_name=AWS_REGION,
        endpoint_url=endpoint_url,
        aws_access_key_id="local",
        aws_secret_access_key="local",
    )


def _aws_resource():
    return boto3.resource("dynamodb", region_name=AWS_REGION)


def _scan_all(table):
    items = []
    kwargs = {}
    while True:
        response = table.scan(**kwargs)
        items.extend(response.get("Items", []))
        last_key = response.get("LastEvaluatedKey")
        if not last_key:
            break
        kwargs["ExclusiveStartKey"] = last_key
    return items


def migrate_table(table_name, local_resource, aws_resource, dry_run=False):
    """Returns {table, source_items, copied}. Raises on any AWS write error
    (caller records it as a per-table failure and keeps going)."""
    items = _scan_all(local_resource.Table(table_name))
    if not items or dry_run:
        return {"table": table_name, "source_items": len(items), "copied": 0}

    aws_table = aws_resource.Table(table_name)
    with aws_table.batch_writer() as batch:
        for item in items:
            batch.put_item(Item=item)

    return {"table": table_name, "source_items": len(items), "copied": len(items)}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="Scan and report counts only; write nothing to AWS")
    parser.add_argument(
        "--table", action="append", dest="tables",
        help="Only migrate this table (repeatable). Defaults to all 15 project tables.")
    parser.add_argument(
        "--local-endpoint", default=LOCAL_ENDPOINT_URL_DEFAULT,
        help=f"DynamoDB Local endpoint (default: {LOCAL_ENDPOINT_URL_DEFAULT})")
    args = parser.parse_args()

    table_names = args.tables or ALL_TABLE_NAMES
    unknown = set(table_names) - set(ALL_TABLE_NAMES)
    if unknown:
        parser.error(f"Unknown table name(s): {sorted(unknown)}. Valid: {ALL_TABLE_NAMES}")

    print(f"Source (local):      {args.local_endpoint}")
    print(f"Destination (AWS):   region {AWS_REGION}")
    print(f"Mode:                {'DRY RUN (no writes)' if args.dry_run else 'LIVE COPY'}")
    print(f"Tables:              {table_names}")
    print()

    local_resource = _local_resource(args.local_endpoint)
    aws_resource = _aws_resource()

    try:
        local_resource.meta.client.list_tables(Limit=1)
    except Exception as exc:
        print(f"FAILURE: local DynamoDB not reachable at {args.local_endpoint}: {exc}")
        sys.exit(1)

    try:
        aws_resource.meta.client.list_tables(Limit=1)
    except Exception as exc:
        print(f"FAILURE: AWS DynamoDB not reachable: {exc}")
        sys.exit(1)

    results = []
    for table_name in table_names:
        try:
            result = migrate_table(table_name, local_resource, aws_resource, dry_run=args.dry_run)
        except Exception as exc:
            result = {"table": table_name, "error": str(exc)}
        results.append(result)

        if "error" in result:
            print(f"  {table_name}: FAILED ({result['error']})")
        elif args.dry_run:
            print(f"  {table_name}: {result['source_items']} item(s) in local (dry run, nothing written)")
        else:
            print(f"  {table_name}: {result['source_items']} item(s) in local -> {result['copied']} copied to AWS")

    print()
    total_copied = sum(r.get("copied", 0) for r in results)
    failed = [r for r in results if "error" in r]
    print(f"Total copied: {total_copied}")
    print(f"Failed tables: {len(failed)}")

    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
