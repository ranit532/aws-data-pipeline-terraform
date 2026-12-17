"""
Lambda: policy administration feed -> Bronze layer (JSON Lines).

The recurring "live" source of the platform, the equivalent of an API feed from
the policy administration, claims and treasury systems. Every run (every 6 hours
when the schedule is on) it lands, per legal entity:

  * new business: new policies and their first premium,
  * premium collections on existing policies,
  * first notifications of loss (new claims) and first claim payments,

as gzipped JSON Lines, one record per line:

    actuarial/feeds/policy_admin/entity=<E>/date=<YYYY-MM-DD>/hour=<HH>/<batch_id>.jsonl.gz
    {"record_type": "policy" | "premium_transaction" | "claim" | "claim_payment",
     "data": {...same columns as the CSV extracts...},
     "_batch_id": "...", "_ingestion_timestamp": "..."}

It also lands today's market data snapshot (FX rates and GBP / EUR yield curves):

    actuarial/market_data/daily/date=<YYYY-MM-DD>/market_data.json

The data is synthetic and consistent with the backfill written by
scripts/generate_insurance_data.py: existing policy ids are sampled from
actuarial/reference/policy_id_ranges.json. If that file is missing (no backfill
uploaded yet) the run is skipped, not failed.

Environment variables (set by Terraform):
    S3_BUCKET_BRONZE, FEED_PREFIX, MARKET_DATA_PREFIX, REFERENCE_PREFIX,
    FEED_SCALE, SNS_ALERT_TOPIC_ARN
"""

import gzip
import io
import json
import logging
import math
import os
import random
from datetime import date, datetime, timedelta, timezone

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger()
logger.setLevel(logging.INFO)

s3 = boto3.client("s3")
sns = boto3.client("sns")

BUCKET = os.environ["S3_BUCKET_BRONZE"]
FEED_PREFIX = os.environ.get("FEED_PREFIX", "actuarial/feeds/policy_admin/")
MARKET_PREFIX = os.environ.get("MARKET_DATA_PREFIX", "actuarial/market_data/")
REFERENCE_PREFIX = os.environ.get("REFERENCE_PREFIX", "actuarial/reference/")
FEED_SCALE = float(os.environ.get("FEED_SCALE", "1.0"))
SNS_TOPIC = os.environ.get("SNS_ALERT_TOPIC_ARN", "")

NON_LIFE = {"MOT", "HOM", "COM", "LIA", "HLT"}
PERILS = {
    "MOT": ["COLLISION", "THEFT", "WINDSCREEN", "THIRD_PARTY_INJURY"],
    "HOM": ["ESCAPE_OF_WATER", "STORM", "FIRE", "THEFT", "SUBSIDENCE"],
    "COM": ["FIRE", "FLOOD", "BUSINESS_INTERRUPTION", "THEFT"],
    "LIA": ["PUBLIC_LIABILITY", "EMPLOYERS_LIABILITY"],
    "HLT": ["INPATIENT", "OUTPATIENT", "DIAGNOSTICS"],
}
CLAIM_FREQ = {"MOT": 0.12, "HOM": 0.07, "COM": 0.05, "LIA": 0.03, "HLT": 0.8}
SEVERITY = {"MOT": 2_130, "HOM": 1_770, "COM": 21_600, "LIA": 14_800, "HLT": 850}
RUNS_PER_YEAR = 365 * 4                       # one run every 6 hours
BASE_10Y = {"GBP": 0.041, "EUR": 0.026}
BASE_FX = {"EUR": 0.86, "USD": 0.78}


def load_ranges():
    try:
        body = s3.get_object(Bucket=BUCKET, Key=f"{REFERENCE_PREFIX}policy_id_ranges.json")["Body"].read()
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("NoSuchKey", "404"):
            return None
        raise
    return json.loads(body)["ranges"]


def existing_policy(rng, r):
    return f"{r['policy_id_prefix']}{rng.randint(1, max(r['max_sequence'], 1)):07d}"


def poisson(rng, lam):
    """Knuth's algorithm; fine for the small means used here."""
    if lam > 50:
        return max(0, int(rng.gauss(lam, math.sqrt(lam))))
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def entity_records(rng, entity, ranges, now, batch_id, id_base):
    """Build one batch of records for one entity."""
    today = now.date()
    records, seq = [], 0

    def next_id():
        nonlocal seq
        seq += 1
        return id_base + seq

    for r in ranges:
        product = r["product_code"]
        years_written = 6 if product in NON_LIFE else 15
        new_per_run = r["max_sequence"] / years_written / RUNS_PER_YEAR * FEED_SCALE
        n_new = poisson(rng, new_per_run)
        for i in range(n_new):
            premium = round(r["median_annual_premium"] * math.exp(rng.gauss(0, 0.35)), 2)
            monthly = product not in ("ANN",) and rng.random() < 0.7
            roll = rng.random()
            prof = "ONR" if roll < 0.06 else ("NSR" if roll < 0.41 else "OTH")
            policy_id = f"{r['policy_id_prefix']}F{now:%Y%m%d%H}{i:04d}"
            expiry = (today + timedelta(days=365)).isoformat() if product in NON_LIFE else None
            records.append(("policy", {
                "policy_id": policy_id, "entity_code": entity, "product_code": product,
                "portfolio_id": f"{entity}-{product}",
                "group_of_contracts_id": f"{entity}-{product}-{today.year}-{prof}",
                "cohort_year": today.year, "profitability_group": prof,
                "measurement_model": r["measurement_model"],
                "inception_date": today.isoformat(), "expiry_date": expiry,
                "premium_frequency": "SINGLE" if product == "ANN" else ("MONTHLY" if monthly else "ANNUAL"),
                "annual_premium": premium,
                "sum_assured": round(r["median_sum_assured"] * math.exp(rng.gauss(0, 0.4)), 0),
                "currency": r["currency"], "policyholder_age": rng.randint(20, 70),
                "gender": rng.choice("FM"), "smoker": rng.random() < 0.12,
                "distribution_channel": rng.choice(["BROKER", "DIRECT", "BANCASSURANCE", "AGGREGATOR"]),
                "status": "IN_FORCE", "status_date": today.isoformat(),
            }))
            amount = round(premium / 12 if monthly else premium, 2)
            for ttype in ("WRITTEN", "COLLECTED"):
                records.append(("premium_transaction", {
                    "transaction_id": next_id(), "policy_id": policy_id, "entity_code": entity,
                    "transaction_date": today.isoformat(), "transaction_type": ttype, "amount": amount,
                    "payment_method": "DIRECT_DEBIT", "currency": r["currency"]}))

        # Monthly collections from the existing book (a slice of it lands every run)
        n_collect = poisson(rng, r["max_sequence"] * 0.75 * 12 / RUNS_PER_YEAR * FEED_SCALE
                            * (0.0 if product == "ANN" else 1.0) * 0.05)
        for _ in range(n_collect):
            policy_id = existing_policy(rng, r)
            amount = round(r["median_annual_premium"] / 12 * math.exp(rng.gauss(0, 0.3)), 2)
            for ttype in ("WRITTEN", "COLLECTED"):
                records.append(("premium_transaction", {
                    "transaction_id": next_id(), "policy_id": policy_id, "entity_code": entity,
                    "transaction_date": today.isoformat(), "transaction_type": ttype, "amount": amount,
                    "payment_method": "DIRECT_DEBIT", "currency": r["currency"]}))

        # New claims (non-life and health)
        if product in NON_LIFE:
            in_force = r["max_sequence"] / years_written
            n_claims = poisson(rng, in_force * CLAIM_FREQ[product] / RUNS_PER_YEAR * FEED_SCALE)
            for i in range(n_claims):
                claim_id = f"CL-{entity}-F{now:%Y%m%d%H}{product}{i:04d}"
                loss = today - timedelta(days=rng.randint(0, 20))
                severity = SEVERITY[product] * math.exp(rng.gauss(0, 1.0)) * (1.15 if r["currency"] == "EUR" else 1)
                paid_now = rng.random() < 0.4
                paid = round(severity * rng.uniform(0.3, 1.0), 2) if paid_now else 0.0
                records.append(("claim", {
                    "claim_id": claim_id, "policy_id": existing_policy(rng, r), "entity_code": entity,
                    "product_code": product, "loss_date": loss.isoformat(), "reported_date": today.isoformat(),
                    "claim_type": rng.choice(PERILS[product]), "status": "OPEN",
                    "case_reserve": round(max(severity - paid, 0), 2), "paid_to_date": paid,
                    "closed_date": None, "currency": r["currency"]}))
                if paid_now:
                    records.append(("claim_payment", {
                        "payment_id": next_id(), "claim_id": claim_id, "entity_code": entity,
                        "payment_date": today.isoformat(), "amount": paid, "payment_type": "INDEMNITY",
                        "currency": r["currency"]}))

    stamp = now.isoformat()
    return [json.dumps({"record_type": t, "data": d, "_batch_id": batch_id, "_ingestion_timestamp": stamp})
            for t, d in records]


def market_snapshot(today: date):
    """Deterministic, gently moving FX and curves for one business day."""
    t = (today - date(2026, 12, 1)).days
    fx, curves = [], []
    for ccy, base in BASE_FX.items():
        rate = base * (1 + 0.012 * math.sin(t / 23) + 0.004 * math.sin(t / 5))
        fx.append({"rate_date": today.isoformat(), "from_currency": ccy, "to_currency": "GBP", "rate": round(rate, 6)})
    for ccy, ten in BASE_10Y.items():
        level = ten + 0.002 * math.sin(t / 31)
        slope = -0.004 if ccy == "GBP" else -0.006
        for tenor in range(1, 51):
            shape = slope * (1 - math.exp(-tenor / 3)) / (tenor / 3) - slope * (1 - math.exp(-10 / 3)) / (10 / 3)
            long_end = -0.0008 * max(tenor - 20, 0) / 10
            curves.append({"curve_date": today.isoformat(), "currency": ccy, "tenor_years": tenor,
                           "spot_rate": round(level + shape + long_end, 6)})
    return {"source": "meridian_market_data_service", "fx_rates": fx, "yield_curves": curves}


def put_gzip_lines(key, lines, now):
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb") as gz:
        gz.write(("\n".join(lines) + "\n").encode("utf-8"))
    # Stored as a .gz object (no Content-Encoding header) so Spark decompresses it by extension.
    s3.put_object(Bucket=BUCKET, Key=key, Body=buf.getvalue(), ContentType="application/gzip",
                  Metadata={"ingestion_timestamp": now.isoformat()})


def alert(subject, message):
    if SNS_TOPIC:
        sns.publish(TopicArn=SNS_TOPIC, Subject=subject[:100], Message=message)


def lambda_handler(event, context):
    event = event or {}
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    batch_id = now.strftime("%Y%m%d_%H%M%S")
    execution_id = event.get("execution_id", "manual")

    ranges = load_ranges()
    if not ranges:
        msg = ("No actuarial/reference/policy_id_ranges.json in Bronze; skipping the feed. "
               "Upload the backfill first (make data upload).")
        logger.warning(msg)
        return {"status": "skipped", "reason": msg, "batch_id": batch_id, "execution_id": execution_id}

    # Same batch -> same records, so a retried run overwrites rather than duplicates.
    rng = random.Random(f"{batch_id}")
    results = {"success": [], "failed": []}
    by_entity = {}
    for r in ranges:
        by_entity.setdefault(r["entity_code"], []).append(r)

    for n, (entity, entity_ranges) in enumerate(sorted(by_entity.items()), start=1):
        try:
            id_base = int(f"9{n}{now:%y%m%d%H}") * 10**5
            lines = entity_records(rng, entity, entity_ranges, now, batch_id, id_base)
            key = f"{FEED_PREFIX}entity={entity}/date={now:%Y-%m-%d}/hour={now:%H}/{batch_id}.jsonl.gz"
            if lines:
                put_gzip_lines(key, lines, now)
            results["success"].append({"entity": entity, "records": len(lines)})
            logger.info("entity=%s records=%d", entity, len(lines))
        except (ClientError, ValueError) as exc:
            logger.error("entity=%s failed: %s", entity, exc)
            results["failed"].append({"entity": entity, "error": str(exc)})

    try:
        snapshot = market_snapshot(now.date())
        s3.put_object(Bucket=BUCKET, Key=f"{MARKET_PREFIX}daily/date={now:%Y-%m-%d}/market_data.json",
                      Body=json.dumps(snapshot).encode("utf-8"), ContentType="application/json")
    except ClientError as exc:
        results["failed"].append({"entity": "market_data", "error": str(exc)})

    logger.info("Feed %s: %d ok, %d failed", batch_id, len(results["success"]), len(results["failed"]))
    if results["failed"]:
        alert(f"[Actuarial Pipeline] Feed partial failure - {batch_id}", json.dumps(results, indent=2))
    if not results["success"]:
        raise RuntimeError(f"Feed failed for every entity: {json.dumps(results['failed'])}")

    return {"status": "ok", "batch_id": batch_id, "execution_id": execution_id, "results": results}
