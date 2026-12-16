"""
Lambda: category reference JSON (Bronze) -> Silver Parquet.

Two invocation modes:
  * Step Functions (default): scans the Bronze reference prefix and, for every
    region, converts the most recently written category JSON (either a Kaggle
    `XX_category_id.json` backfill file or a live API response).
  * S3 event: converts exactly the objects named in event["Records"].

Output: Parquet dataset partitioned by region, registered in the Glue catalog
as <silver_db>.clean_reference_data. Each region partition is overwritten, so
reruns are idempotent.

Columns: category_id, category_name, assignable, channel_id, kind, etag,
         _ingestion_timestamp, _source_file, region (partition)

Requires the AWS SDK for pandas (awswrangler) Lambda layer.
"""

import json
import logging
import os
from datetime import datetime, timezone
from urllib.parse import unquote_plus

import awswrangler as wr
import boto3
import pandas as pd

logger = logging.getLogger()
logger.setLevel(logging.INFO)

s3 = boto3.client("s3")
sns = boto3.client("sns")

BRONZE_BUCKET = os.environ["S3_BUCKET_BRONZE"]
RAW_REF_PREFIX = os.environ.get("RAW_REFERENCE_PREFIX", "youtube/raw_statistics_reference_data/")
SILVER_BUCKET = os.environ["S3_BUCKET_SILVER"]
SILVER_PREFIX = os.environ.get("SILVER_PREFIX", "youtube/reference_data/")
GLUE_DB = os.environ["GLUE_DB_SILVER"]
GLUE_TABLE = os.environ.get("GLUE_TABLE_REFERENCE", "clean_reference_data")
SNS_TOPIC = os.environ.get("SNS_ALERT_TOPIC_ARN", "")

SILVER_PATH = f"s3://{SILVER_BUCKET}/{SILVER_PREFIX}"
COLUMN_MAP = {
    "id": "category_id",
    "snippet.title": "category_name",
    "snippet.assignable": "assignable",
    "snippet.channelId": "channel_id",
    "kind": "kind",
    "etag": "etag",
}


def region_from_key(key):
    for part in key.split("/"):
        if part.startswith("region="):
            return part.split("=", 1)[1].lower()
    return "unknown"


def latest_object_per_region():
    """[(bucket, key)] for the newest .json under each region= partition."""
    newest = {}
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=BRONZE_BUCKET, Prefix=RAW_REF_PREFIX):
        for obj in page.get("Contents", []):
            if not obj["Key"].lower().endswith(".json"):
                continue
            region = region_from_key(obj["Key"])
            if region not in newest or obj["LastModified"] > newest[region]["LastModified"]:
                newest[region] = obj
    return [(BRONZE_BUCKET, o["Key"]) for o in newest.values()]


def objects_from_event(event):
    records = event.get("Records") or ([event] if "s3" in event else [])
    return [(r["s3"]["bucket"]["name"], unquote_plus(r["s3"]["object"]["key"])) for r in records]


def to_frame(raw, key):
    items = raw.get("items") if isinstance(raw, dict) else None
    if not isinstance(items, list) or not items:
        raise ValueError(f"No category items in {key}")

    df = pd.json_normalize(items)
    if "id" not in df.columns or "snippet.title" not in df.columns:
        raise ValueError(f"Unexpected schema in {key}: {list(df.columns)}")

    df = df[[c for c in COLUMN_MAP if c in df.columns]].rename(columns=COLUMN_MAP)
    for col in COLUMN_MAP.values():
        if col not in df.columns:
            df[col] = None

    df["category_id"] = df["category_id"].astype(str)
    df["assignable"] = df["assignable"].astype("boolean")
    df = df.drop_duplicates(subset=["category_id"], keep="last")

    df["_ingestion_timestamp"] = datetime.now(timezone.utc).isoformat()
    df["_source_file"] = key
    df["region"] = region_from_key(key)
    return df[list(COLUMN_MAP.values()) + ["_ingestion_timestamp", "_source_file", "region"]]


def lambda_handler(event, context):
    event = event or {}
    targets = objects_from_event(event) or latest_object_per_region()
    logger.info("Converting %d reference file(s)", len(targets))

    processed, errors = [], []
    for bucket, key in targets:
        try:
            raw = json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read().decode("utf-8"))
            df = to_frame(raw, key)
            wr.s3.to_parquet(
                df=df,
                path=SILVER_PATH,
                dataset=True,
                database=GLUE_DB,
                table=GLUE_TABLE,
                partition_cols=["region"],
                mode="overwrite_partitions",
                schema_evolution=True,
                compression="snappy",
            )
            processed.append({"key": key, "region": df["region"].iat[0], "rows": len(df)})
            logger.info("Wrote %d categories for region=%s", len(df), df["region"].iat[0])
        except Exception as exc:  # noqa: BLE001 - report every failure, keep going
            logger.exception("Failed on s3://%s/%s", bucket, key)
            errors.append({"key": key, "error": str(exc)})

    if errors and SNS_TOPIC:
        sns.publish(
            TopicArn=SNS_TOPIC,
            Subject="[YT Pipeline] Silver reference transform failed",
            Message=json.dumps(errors, indent=2),
        )

    return {
        "processed_count": len(processed),
        "error_count": len(errors),
        "processed": processed,
        "errors": errors,
    }
