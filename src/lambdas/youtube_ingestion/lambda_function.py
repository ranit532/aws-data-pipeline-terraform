"""
Lambda: YouTube Data API v3 ingestion -> Bronze layer (raw JSON).

For each configured region it pulls the current "mostPopular" chart (top 50
videos) and the video-category mapping, and lands the raw API responses in the
Bronze bucket with Hive-style partitions:

    youtube/raw_statistics_api/region=<r>/date=<YYYY-MM-DD>/hour=<HH>/<ingestion_id>.json
    youtube/raw_statistics_reference_data/region=<r>/date=<YYYY-MM-DD>/<r>_category_id.json

Security:
  * The API key is read from AWS Secrets Manager at runtime (never from an env
    var, code, or Terraform state) and is never logged.
  * If no key has been stored yet, live ingestion is skipped (status "skipped")
    so the rest of the pipeline can still run on the Kaggle backfill.

Environment variables (set by Terraform):
    S3_BUCKET_BRONZE, RAW_STATISTICS_PREFIX, RAW_REFERENCE_PREFIX,
    YOUTUBE_REGIONS, YOUTUBE_API_SECRET_ID, SNS_ALERT_TOPIC_ARN
"""

import json
import logging
import os
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger()
logger.setLevel(logging.INFO)

s3 = boto3.client("s3")
sns = boto3.client("sns")
secrets = boto3.client("secretsmanager")

BUCKET = os.environ["S3_BUCKET_BRONZE"]
RAW_STATS_PREFIX = os.environ.get("RAW_STATISTICS_PREFIX", "youtube/raw_statistics_api/")
RAW_REF_PREFIX = os.environ.get("RAW_REFERENCE_PREFIX", "youtube/raw_statistics_reference_data/")
REGIONS = [r.strip().upper() for r in os.environ.get("YOUTUBE_REGIONS", "US").split(",") if r.strip()]
SECRET_ID = os.environ["YOUTUBE_API_SECRET_ID"]
SNS_TOPIC = os.environ.get("SNS_ALERT_TOPIC_ARN", "")

API_BASE = "https://www.googleapis.com/youtube/v3"
MAX_RESULTS = 50
PLACEHOLDER_VALUES = {"", "REPLACE_ME", "changeme"}


def get_api_key():
    """Return the API key from Secrets Manager, or None if it has not been set."""
    try:
        value = secrets.get_secret_value(SecretId=SECRET_ID)["SecretString"]
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ResourceNotFoundException":
            return None  # secret exists but has no value yet
        raise
    # Accept either a raw string or {"api_key": "..."}.
    try:
        parsed = json.loads(value)
        if isinstance(parsed, dict):
            value = parsed.get("api_key", "")
    except json.JSONDecodeError:
        pass
    value = (value or "").strip()
    return None if value in PLACEHOLDER_VALUES else value


def call_api(endpoint, params, api_key):
    query = urlencode({**params, "key": api_key})
    req = Request(f"{API_BASE}/{endpoint}?{query}", headers={"Accept": "application/json"})
    with urlopen(req, timeout=30) as resp:  # nosec B310 - fixed https endpoint
        return json.loads(resp.read().decode("utf-8"))


def put_json(key, payload, now):
    s3.put_object(
        Bucket=BUCKET,
        Key=key,
        Body=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        ContentType="application/json",
        Metadata={"ingestion_timestamp": now.isoformat(), "source": "youtube_data_api_v3"},
    )


def alert(subject, message):
    if SNS_TOPIC:
        sns.publish(TopicArn=SNS_TOPIC, Subject=subject[:100], Message=message)


def safe_error(exc):
    """Error text with the API key stripped (urllib errors can echo the URL)."""
    text = str(exc)
    return text.split("key=")[0] if "key=" in text else text


def lambda_handler(event, context):
    event = event or {}
    now = datetime.now(timezone.utc)
    date_part, hour_part = now.strftime("%Y-%m-%d"), now.strftime("%H")
    ingestion_id = now.strftime("%Y%m%d_%H%M%S")
    execution_id = event.get("execution_id", "manual")

    api_key = get_api_key()
    if not api_key:
        msg = (
            "No YouTube API key stored in Secrets Manager; skipping live ingestion. "
            "Run scripts/set_youtube_api_key.sh to enable it."
        )
        logger.warning(msg)
        return {"status": "skipped", "reason": msg, "ingestion_id": ingestion_id, "execution_id": execution_id}

    results = {"success": [], "failed": []}

    for region_upper in REGIONS:
        region = region_upper.lower()
        meta = {
            "ingestion_id": ingestion_id,
            "execution_id": execution_id,
            "region": region,
            "ingestion_timestamp": now.isoformat(),
            "source": "youtube_data_api_v3",
        }
        try:
            trending = call_api(
                "videos",
                {
                    "part": "snippet,statistics,contentDetails",
                    "chart": "mostPopular",
                    "regionCode": region_upper,
                    "maxResults": MAX_RESULTS,
                },
                api_key,
            )
            trending["_pipeline_metadata"] = {**meta, "video_count": len(trending.get("items", []))}
            stats_key = (
                f"{RAW_STATS_PREFIX}region={region}/date={date_part}/hour={hour_part}/{ingestion_id}.json"
            )
            put_json(stats_key, trending, now)

            categories = call_api("videoCategories", {"part": "snippet", "regionCode": region_upper}, api_key)
            categories["_pipeline_metadata"] = meta
            ref_key = f"{RAW_REF_PREFIX}region={region}/date={date_part}/{region}_category_id.json"
            put_json(ref_key, categories, now)

            logger.info("region=%s videos=%s", region, trending["_pipeline_metadata"]["video_count"])
            results["success"].append(region)
        except (HTTPError, URLError, ClientError, ValueError) as exc:
            err = safe_error(exc)
            logger.error("region=%s failed: %s", region, err)
            results["failed"].append({"region": region, "error": err})

    logger.info("Ingestion %s: %d ok, %d failed", ingestion_id, len(results["success"]), len(results["failed"]))

    if results["failed"]:
        alert(f"[YT Pipeline] Ingestion partial failure - {ingestion_id}", json.dumps(results, indent=2))
    if not results["success"]:
        # Nothing landed at all: fail the task so Step Functions routes to the failure branch.
        raise RuntimeError(f"Ingestion failed for every region: {json.dumps(results['failed'])}")

    return {"status": "ok", "ingestion_id": ingestion_id, "execution_id": execution_id, "results": results}
