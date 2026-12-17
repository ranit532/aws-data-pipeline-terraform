"""
Operations API: data uploads, pipeline runs and layer reconciliation.

Uploads use the same validation rules as the upload intake Lambda (imported from
src/lambdas/upload_intake), so a bad file is refused in the browser with the
exact reason before it reaches S3. An accepted file is written to
s3://<bronze>/landing/<table>/, and the S3 -> EventBridge -> Step Functions
trigger does the rest; the Lambda re-validates it as the authoritative check.

Environment
  BRONZE_BUCKET, STATE_MACHINE_ARN, MAX_UPLOAD_MB, AWS_REGION
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import boto3
from fastapi import APIRouter, File, Form, HTTPException, UploadFile

for p in (Path(__file__).resolve().parents[2] / "src" / "lambdas" / "upload_intake", Path("/app/upload_intake")):
    sys.path.insert(0, str(p))
import lambda_function as intake  # noqa: E402

BRONZE = os.environ.get("BRONZE_BUCKET", "")
STATE_MACHINE = os.environ.get("STATE_MACHINE_ARN", "")
REGION = os.environ.get("AWS_REGION")
MAX_BYTES = int(float(os.environ.get("MAX_UPLOAD_MB", "100")) * 1024 * 1024)
RAW, LANDING, REJECTED = "actuarial/raw/", "landing/", "rejected/"
NAME = re.compile(r"[^A-Za-z0-9._-]+")

router = APIRouter(prefix="/api")
_s3 = boto3.client("s3", region_name=REGION)
_sfn = boto3.client("stepfunctions", region_name=REGION)
_cache: dict[str, tuple[float, object]] = {}
_lock = threading.Lock()


def cached(key: str, ttl: float, fn: Callable[[], object]):
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
    value = fn()
    with _lock:
        _cache[key] = (time.time(), value)
    return value


def need(value: str, what: str) -> str:
    if not value:
        raise HTTPException(503, f"{what} is not configured for this deployment")
    return value


def iso(dt) -> str | None:
    return dt.astimezone(timezone.utc).isoformat() if dt else None


# ---------------------------------------------------------------------------
# Uploads
# ---------------------------------------------------------------------------
@router.get("/uploads/tables")
def upload_tables():
    return {"max_mb": MAX_BYTES // 1048576,
            "tables": [{"table": t, "key": intake.KEYS[t], "columns": [c for c, _ in cols]}
                       for t, cols in intake.COLUMNS.items()]}


@router.post("/uploads")
async def upload(table: str = Form(...), file: UploadFile = File(...)):
    need(BRONZE, "The Bronze bucket")
    if table not in intake.COLUMNS:
        raise HTTPException(400, f"unknown table {table!r}")
    name = NAME.sub("_", Path(file.filename or "upload.csv").name)[:100]
    if not (name.endswith(".csv") or name.endswith(".csv.gz")):
        raise HTTPException(400, "upload a .csv or .csv.gz file")
    body = await file.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise HTTPException(413, f"the file is larger than {MAX_BYTES // 1048576} MB")
    try:
        rows = intake.validate(table, body, name.endswith(".gz"))
    except intake.UploadRejected as exc:
        raise HTTPException(422, str(exc))
    except (UnicodeDecodeError, OSError):
        raise HTTPException(422, "the file is not UTF-8 CSV (or not valid gzip)")
    key = f"{LANDING}{table}/{datetime.now(timezone.utc):%Y%m%dT%H%M%S}_{name}"
    _s3.put_object(Bucket=BRONZE, Key=key, Body=body,
                   ContentType="application/gzip" if name.endswith(".gz") else "text/csv")
    with _lock:
        _cache.clear()
    return {"key": key, "table": table, "rows": rows,
            "message": "Uploaded. The pipeline starts automatically and Gold refreshes in about 15 minutes."}


def _objects(prefix: str, limit: int = 200) -> list[dict]:
    out, token = [], None
    while len(out) < limit:
        kw = {"Bucket": BRONZE, "Prefix": prefix, "MaxKeys": 1000}
        if token:
            kw["ContinuationToken"] = token
        page = _s3.list_objects_v2(**kw)
        out += page.get("Contents", [])
        if not page.get("IsTruncated"):
            break
        token = page["NextContinuationToken"]
    return out


@router.get("/uploads")
def uploads():
    need(BRONZE, "The Bronze bucket")

    def load():
        items = []
        for o in _objects(LANDING):
            parts = o["Key"].split("/")
            items.append({"status": "queued", "table": parts[1] if len(parts) > 2 else "?",
                          "file": parts[-1], "at": iso(o["LastModified"]), "rows": None, "detail": None})
        accepted = [o for t in intake.COLUMNS for o in _objects(f"{RAW}{t}/entity=UPLOADS/")]
        rejected = _objects(REJECTED)
        recent = sorted(accepted + rejected, key=lambda o: o["LastModified"], reverse=True)[:40]
        for o in recent:
            meta = _s3.head_object(Bucket=BRONZE, Key=o["Key"]).get("Metadata", {})
            ok = o["Key"].startswith(RAW)
            items.append({"status": "accepted" if ok else "rejected",
                          "table": o["Key"].split("/")[2 if ok else 1],
                          "file": o["Key"].rsplit("/", 1)[-1], "at": iso(o["LastModified"]),
                          "rows": int(meta["rows"]) if meta.get("rows", "").isdigit() else None,
                          "detail": meta.get("reason")})
        return sorted(items, key=lambda i: i["at"] or "", reverse=True)

    return cached("uploads", 10, load)


# ---------------------------------------------------------------------------
# Pipeline runs
# ---------------------------------------------------------------------------
def _trigger(inp: dict) -> str:
    key = inp.get("detail", {}).get("object", {}).get("key")
    if key:
        return f"upload: {key.removeprefix(LANDING)}"
    return {"eventbridge_schedule": "schedule"}.get(inp.get("triggered_by", ""), inp.get("triggered_by") or "manual")


@router.get("/pipeline/runs")
def runs():
    need(STATE_MACHINE, "The state machine")

    def load():
        out = []
        for e in _sfn.list_executions(stateMachineArn=STATE_MACHINE, maxResults=15)["executions"]:
            d = _sfn.describe_execution(executionArn=e["executionArn"])
            try:
                inp = json.loads(d.get("input") or "{}")
            except ValueError:
                inp = {}
            err = d.get("error") or ""
            if d.get("cause"):
                err = f"{err}: {d['cause'][:300]}"
            out.append({"name": e["name"], "status": e["status"], "trigger": _trigger(inp),
                        "started": iso(e.get("startDate")), "stopped": iso(e.get("stopDate")),
                        "error": err or None})
        return out

    return cached("runs", 8, load)


@router.post("/pipeline/run")
def run_now():
    need(STATE_MACHINE, "The state machine")
    running = _sfn.list_executions(stateMachineArn=STATE_MACHINE, statusFilter="RUNNING", maxResults=1)
    if running["executions"]:
        raise HTTPException(409, "A pipeline run is already in progress.")
    e = _sfn.start_execution(stateMachineArn=STATE_MACHINE, input=json.dumps({"triggered_by": "dashboard"}))
    with _lock:
        _cache.pop("runs", None)
    return {"execution_arn": e["executionArn"]}


# ---------------------------------------------------------------------------
# Reconciliation: Bronze files vs Silver rows vs Gold
# ---------------------------------------------------------------------------
def reconciliation(query_silver: Callable[[str], list[dict]], silver_db: str):
    need(BRONZE, "The Bronze bucket")

    def load():
        tables = list(intake.COLUMNS)
        sql = " UNION ALL ".join(
            f"SELECT '{t}' AS tbl, COUNT(*) AS rows_, COUNT(DISTINCT {intake.KEYS[t]}) AS keys_, "
            f"SUM(CASE WHEN \"_source\" = 'upload_csv' THEN 1 ELSE 0 END) AS from_uploads, "
            f"CAST(MAX(\"_processed_at\") AS varchar) AS processed_at FROM \"{silver_db}\".{t}" for t in tables)
        silver = {r["tbl"]: r for r in query_silver(sql)}
        out = []
        for t in tables:
            objs = _objects(f"{RAW}{t}/", limit=5000)
            uploads = [o for o in objs if "/entity=UPLOADS/" in o["Key"]]
            s = silver.get(t, {})
            out.append({"table": t, "bronze_files": len(objs), "bronze_mb": round(sum(o["Size"] for o in objs) / 1048576, 1),
                        "upload_files": len(uploads), "silver_rows": s.get("rows_"), "silver_keys": s.get("keys_"),
                        "silver_from_uploads": s.get("from_uploads"), "silver_processed_at": s.get("processed_at"),
                        "unique_keys": s.get("rows_") is not None and s.get("rows_") == s.get("keys_")})
        return out

    return cached("recon", 60, load)
