"""
Lambda: data quality gate over the Silver layer.

Runs before the Gold aggregation. Gold is only rebuilt when every check passes.

Checks per table (on a sample of up to 10,000 rows read through Athena):
  1. row_count   - at least DQ_MIN_ROW_COUNT rows
  2. schema      - critical columns exist
  3. null_pct    - critical columns at most DQ_MAX_NULL_PERCENT % null
  4. value_range - views are non-negative and below a sanity ceiling
  5. freshness   - newest processing timestamp within FRESHNESS_HOURS

Expected event (sent by Step Functions):
    {"database": "<silver db>", "tables": ["clean_statistics", "clean_reference_data"]}

Returns {"quality_passed": bool, "checks_passed": int, "checks_total": int, "details": [...]}.
Detail messages contain only counts and column names, never row values.
"""

import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone

import awswrangler as wr
import boto3
import pandas as pd

logger = logging.getLogger()
logger.setLevel(logging.INFO)

sns = boto3.client("sns")

WORKGROUP = os.environ["ATHENA_WORKGROUP"]
DEFAULT_DB = os.environ.get("GLUE_DB_SILVER", "")
SNS_TOPIC = os.environ.get("SNS_ALERT_TOPIC_ARN", "")
MIN_ROW_COUNT = int(os.environ.get("DQ_MIN_ROW_COUNT", "10"))
MAX_NULL_PCT = float(os.environ.get("DQ_MAX_NULL_PERCENT", "5"))
MAX_VIEWS = 50_000_000_000
FRESHNESS_HOURS = 48
SAMPLE_ROWS = 10_000
IDENTIFIER = re.compile(r"^[A-Za-z0-9_]+$")

CRITICAL_COLUMNS = {
    "clean_statistics": ["video_id", "title", "channel_title", "views", "region"],
    "clean_reference_data": ["category_id", "category_name", "region"],
}
TIMESTAMP_COLUMNS = ["_processed_at", "_ingestion_timestamp"]


def result(check, table, passed, message, **extra):
    return {"check": check, "table": table, "passed": bool(passed), "message": message, **extra}


def run_checks(df, table):
    checks = [
        result("row_count", table, len(df) >= MIN_ROW_COUNT, f"{len(df)} rows (min {MIN_ROW_COUNT})", value=len(df))
    ]

    expected = CRITICAL_COLUMNS.get(table, [])
    missing = sorted(set(expected) - set(df.columns))
    checks.append(result("schema", table, not missing, f"missing: {missing}" if missing else "all present"))

    for col in expected:
        if col not in df.columns:
            continue
        pct = float(df[col].isna().mean() * 100) if len(df) else 0.0
        checks.append(
            result("null_pct", table, pct <= MAX_NULL_PCT, f"{col}: {pct:.2f}% null (max {MAX_NULL_PCT}%)",
                   column=col, value=round(pct, 2))
        )

    if "views" in df.columns:
        views = pd.to_numeric(df["views"], errors="coerce")
        negative, extreme = int((views < 0).sum()), int((views > MAX_VIEWS).sum())
        checks.append(
            result("value_range", table, negative == 0 and extreme == 0,
                   f"views: {negative} negative, {extreme} > {MAX_VIEWS}")
        )

    ts_col = next((c for c in TIMESTAMP_COLUMNS if c in df.columns), None)
    if ts_col:
        latest = pd.to_datetime(df[ts_col], utc=True, errors="coerce").max()
        cutoff = datetime.now(timezone.utc) - timedelta(hours=FRESHNESS_HOURS)
        ok = pd.notna(latest) and latest >= cutoff
        checks.append(result("freshness", table, ok, f"latest {ts_col}={latest}, cutoff={cutoff.isoformat()}"))

    return checks


def lambda_handler(event, context):
    event = event or {}
    database = event.get("database") or DEFAULT_DB
    tables = event.get("tables") or ["clean_statistics"]

    details = []
    for table in tables:
        if not IDENTIFIER.match(table) or not IDENTIFIER.match(database):
            details.append(result("read_table", table, False, "invalid identifier"))
            continue
        try:
            df = wr.athena.read_sql_query(
                sql=f'SELECT * FROM "{table}" LIMIT {SAMPLE_ROWS}',
                database=database,
                workgroup=WORKGROUP,
                ctas_approach=False,
            )
        except Exception as exc:  # noqa: BLE001
            logger.error("Could not read %s.%s: %s", database, table, exc)
            details.append(result("read_table", table, False, f"read failed: {exc}"))
            continue
        details.extend(run_checks(df, table))

    for d in details:
        logger.info("%-11s %-22s %s  %s", d["check"], d["table"], "PASS" if d["passed"] else "FAIL", d["message"])

    passed = sum(d["passed"] for d in details)
    overall = bool(details) and passed == len(details)
    logger.info("DQ summary: %d/%d passed -> %s", passed, len(details), "PASS" if overall else "FAIL")

    if not overall and SNS_TOPIC:
        sns.publish(
            TopicArn=SNS_TOPIC,
            Subject="[YT Pipeline] Data quality checks FAILED",
            Message=json.dumps([d for d in details if not d["passed"]], indent=2, default=str),
        )

    return {
        "quality_passed": overall,
        "checks_passed": int(passed),
        "checks_total": len(details),
        "details": json.loads(json.dumps(details, default=str)),
    }
