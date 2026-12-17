"""
Upload intake: validates a file dropped in the Bronze landing zone and promotes
it into the raw extracts the Glue job reads.

Trigger: Step Functions, started by an EventBridge rule on
  s3://<bronze>/landing/<table>/<file>.csv[.gz]   (S3 "Object Created")

Checks (the file is rejected on the first failure):
  * <table> is one of the five extract tables and the file is .csv or .csv.gz
  * at most MAX_UPLOAD_MB
  * the header matches the table's columns exactly, in order (the Glue job
    reads CSV by position against an explicit schema)
  * every row: key present, entity_code is a known entity, dates are
    YYYY-MM-DD, numbers parse, booleans are true/false

Accepted:  copied to actuarial/raw/<table>/entity=UPLOADS/upload_<ts>Z_<name>
           (the Glue job treats rows from upload_<ts>Z files as newer than the
           backfill, so an upload can correct existing records)
Rejected:  moved to rejected/<table>/<ts>Z_<name> with the reason in its
           metadata, then the function raises UploadRejected so the state
           machine alerts and stops.
"""
from __future__ import annotations

import csv
import gzip
import io
import json
import os
import re
from datetime import date, datetime, timezone

import boto3

s3 = boto3.client("s3")

BRONZE = os.environ.get("S3_BUCKET_BRONZE", "")
RAW_PREFIX = os.environ.get("RAW_PREFIX", "actuarial/raw/")
LANDING_PREFIX = os.environ.get("LANDING_PREFIX", "landing/")
REJECTED_PREFIX = os.environ.get("REJECTED_PREFIX", "rejected/")
ENTITIES = set(os.environ.get("ENTITIES", "UKL,UKG,IEL,DEH,FRG").split(","))
MAX_BYTES = int(float(os.environ.get("MAX_UPLOAD_MB", "100")) * 1024 * 1024)
MAX_ERRORS = 20

# Column order must match SCHEMAS in src/glue_jobs/bronze_to_silver_actuarial.py.
S, D, B, N, I = "string", "date", "bool", "number", "int"
COLUMNS: dict[str, list[tuple[str, str]]] = {
    "policies": [
        ("policy_id", S), ("entity_code", S), ("product_code", S), ("portfolio_id", S),
        ("group_of_contracts_id", S), ("cohort_year", I), ("profitability_group", S), ("measurement_model", S),
        ("inception_date", D), ("expiry_date", D), ("premium_frequency", S), ("annual_premium", N),
        ("sum_assured", N), ("currency", S), ("policyholder_age", I), ("gender", S), ("smoker", B),
        ("distribution_channel", S), ("status", S), ("status_date", D)],
    "premium_transactions": [
        ("transaction_id", I), ("policy_id", S), ("entity_code", S), ("transaction_date", D),
        ("transaction_type", S), ("amount", N), ("payment_method", S), ("currency", S)],
    "claims": [
        ("claim_id", S), ("policy_id", S), ("entity_code", S), ("product_code", S), ("loss_date", D),
        ("reported_date", D), ("claim_type", S), ("status", S), ("case_reserve", N), ("paid_to_date", N),
        ("closed_date", D), ("currency", S)],
    "claim_payments": [
        ("payment_id", I), ("claim_id", S), ("entity_code", S), ("payment_date", D), ("amount", N),
        ("payment_type", S), ("currency", S)],
    "expenses": [
        ("expense_id", S), ("entity_code", S), ("product_code", S), ("period_month", S), ("expense_type", S),
        ("is_attributable", B), ("amount", N), ("cost_centre", S), ("currency", S)],
}
KEYS = {"policies": "policy_id", "premium_transactions": "transaction_id", "claims": "claim_id",
        "claim_payments": "payment_id", "expenses": "expense_id"}
KEY_RE = re.compile(r"^" + re.escape(LANDING_PREFIX) + r"(?P<table>[a-z_]+)/(?P<name>[A-Za-z0-9._-]{1,120}\.csv(\.gz)?)$")


class UploadRejected(Exception):
    pass


def _valid(kind: str, value: str) -> bool:
    if value == "":
        return True  # nulls are allowed except for the key and entity (checked separately)
    try:
        if kind == D:
            date.fromisoformat(value)
        elif kind == N:
            float(value)
        elif kind == I:
            int(value)
        elif kind == B:
            return value.lower() in ("true", "false")
    except ValueError:
        return False
    return True


def validate(table: str, body: bytes, gz: bool) -> int:
    text = gzip.decompress(body) if gz else body
    reader = csv.reader(io.StringIO(text.decode("utf-8-sig")))
    header = next(reader, None)
    expected = [c for c, _ in COLUMNS[table]]
    if header is None:
        raise UploadRejected("the file is empty")
    if [h.strip() for h in header] != expected:
        raise UploadRejected(f"header does not match {table}: expected {','.join(expected)}")
    key_idx = expected.index(KEYS[table])
    ent_idx = expected.index("entity_code")
    errors, rows = [], 0
    for line_no, row in enumerate(reader, start=2):
        if not row:
            continue
        rows += 1
        if len(row) != len(expected):
            errors.append(f"line {line_no}: {len(row)} fields, expected {len(expected)}")
        elif not row[key_idx].strip():
            errors.append(f"line {line_no}: {KEYS[table]} is empty")
        elif row[ent_idx].strip().upper() not in ENTITIES:
            errors.append(f"line {line_no}: unknown entity_code {row[ent_idx][:10]!r}")
        else:
            for (col, kind), value in zip(COLUMNS[table], row):
                if not _valid(kind, value.strip()):
                    errors.append(f"line {line_no}: {col}={value[:20]!r} is not a valid {kind}")
                    break
        if len(errors) >= MAX_ERRORS:
            break
    if errors:
        raise UploadRejected("; ".join(errors))
    if rows == 0:
        raise UploadRejected("the file has a header but no rows")
    return rows


def lambda_handler(event, context):
    detail = event.get("detail", {})
    bucket = detail.get("bucket", {}).get("name")
    key = detail.get("object", {}).get("key", "")
    if bucket != BRONZE:
        raise UploadRejected(f"unexpected bucket {bucket!r}")
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")

    m = KEY_RE.match(key)
    table = m.group("table") if m else key[len(LANDING_PREFIX):].split("/")[0]
    name = m.group("name") if m else key.rsplit("/", 1)[-1][:120]
    try:
        if not m or table not in COLUMNS:
            raise UploadRejected(f"uploads go to {LANDING_PREFIX}<table>/<file>.csv[.gz], with <table> one of "
                                 f"{', '.join(COLUMNS)}")
        head = s3.head_object(Bucket=BRONZE, Key=key)
        if head["ContentLength"] > MAX_BYTES:
            raise UploadRejected(f"the file is larger than {MAX_BYTES // 1048576} MB")
        body = s3.get_object(Bucket=BRONZE, Key=key)["Body"].read()
        rows = validate(table, body, name.endswith(".gz"))
    except UploadRejected as exc:
        reason = str(exc)[:1500]
        target = f"{REJECTED_PREFIX}{table}/{ts}Z_{name}"
        try:
            s3.copy_object(Bucket=BRONZE, Key=target, CopySource={"Bucket": BRONZE, "Key": key},
                           MetadataDirective="REPLACE",
                           Metadata={"reason": reason.encode("ascii", "replace").decode()[:1500],
                                     "original-key": key[:500]})
            s3.delete_object(Bucket=BRONZE, Key=key)
        except s3.exceptions.ClientError:
            pass
        print(json.dumps({"event": "upload_rejected", "key": key, "reason": reason}))
        raise UploadRejected(f"{name}: {reason}") from None

    target = f"{RAW_PREFIX}{table}/entity=UPLOADS/upload_{ts}Z_{name}"
    s3.copy_object(Bucket=BRONZE, Key=target, CopySource={"Bucket": BRONZE, "Key": key},
                   MetadataDirective="REPLACE",
                   Metadata={"rows": str(rows), "original-key": key[:500], "uploaded-at": ts + "Z"})
    s3.delete_object(Bucket=BRONZE, Key=key)
    result = {"table": table, "file": name, "rows": rows, "target_key": target, "uploaded_at": ts + "Z"}
    print(json.dumps({"event": "upload_accepted", **result}))
    return result
