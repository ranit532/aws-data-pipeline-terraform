"""
Lambda: actuarial JSON (Bronze) -> Silver Parquet.

Converts the small, deeply nested JSON deliveries into flat Silver tables. The
large CSV extracts and the policy admin feed go through the Glue job instead.

  Bronze                                                    Silver table
  actuarial/valuation/ifrs17/valuation_date=*/entity=*/     ifrs17_measurement   (one row per group of contracts)
                                                            entity_financials    (one row per entity and quarter)
  actuarial/valuation/solvency2/valuation_date=*/entity=*/  sii_own_funds        (one row per own-funds item)
                                                            sii_scr              (one row per SCR sub-module)
                                                            sii_mcr_inputs       (linear MCR and absolute floor)
                                                            sii_own_funds_movements (analysis of change drivers)
  actuarial/market_data/**.json                             fx_rates, yield_curves
  actuarial/reference/entities.json, products.json          ref_entities, ref_products

Every run is a full refresh (mode="overwrite"), so reruns are idempotent. When
the same valuation date and entity was delivered twice, the newest file wins.

Returns {"processed_count", "error_count", "tables": {name: rows}, "errors": [...]}.
Requires the AWS SDK for pandas (awswrangler) Lambda layer.
"""

import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import awswrangler as wr
import boto3
import pandas as pd

logger = logging.getLogger()
logger.setLevel(logging.INFO)

s3 = boto3.client("s3")
sns = boto3.client("sns")

BRONZE_BUCKET = os.environ["S3_BUCKET_BRONZE"]
VALUATION_PREFIX = os.environ.get("VALUATION_PREFIX", "actuarial/valuation/")
MARKET_PREFIX = os.environ.get("MARKET_DATA_PREFIX", "actuarial/market_data/")
REFERENCE_PREFIX = os.environ.get("REFERENCE_PREFIX", "actuarial/reference/")
SILVER_BUCKET = os.environ["S3_BUCKET_SILVER"]
SILVER_PREFIX = os.environ.get("SILVER_PREFIX", "actuarial/")
GLUE_DB = os.environ["GLUE_DB_SILVER"]
SNS_TOPIC = os.environ.get("SNS_ALERT_TOPIC_ARN", "")

AMOUNT_COLUMNS_IFRS17 = [
    "expected_premiums", "expected_claims", "expected_investment_component", "expected_expenses",
    "bel_opening", "bel_closing", "ra_opening", "ra_new_business", "ra_release", "ra_changes_in_estimates",
    "ra_closing", "csm_opening", "csm_new_business", "csm_interest_accretion", "csm_changes_in_estimates",
    "csm_release", "csm_closing", "lc_opening", "lc_new_business", "lc_changes_in_estimates", "lc_release",
    "lc_closing", "paa_insurance_revenue", "insurance_finance_expense", "locked_in_rate",
    "current_discount_rate_10y", "coverage_units_current",
]


def list_json(prefix):
    keys = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BRONZE_BUCKET, Prefix=prefix):
        for obj in page.get("Contents", []):
            if obj["Key"].lower().endswith(".json"):
                keys.append((obj["Key"], obj["LastModified"]))
    return keys


def read_json(key):
    return json.loads(s3.get_object(Bucket=BRONZE_BUCKET, Key=key)["Body"].read().decode("utf-8"))


def read_many(keys):
    with ThreadPoolExecutor(max_workers=16) as pool:
        return list(pool.map(lambda k: (k, read_json(k)), keys))


def newest_per(keys_with_time, docs, id_fn):
    """Keep only the newest delivery per id (e.g. valuation date + entity)."""
    stamp = dict(keys_with_time)
    best = {}
    for key, doc in docs:
        ident = id_fn(doc)
        if ident not in best or stamp[key] > stamp[best[ident][0]]:
            best[ident] = (key, doc)
    return list(best.values())


def ifrs17_frames(keys):
    docs = newest_per(keys, read_many([k for k, _ in keys]), lambda d: (d["valuation_date"], d["entity_code"]))
    rows, entity_rows = [], []
    for key, doc in docs:
        base = {"valuation_date": doc["valuation_date"], "entity_code": doc["entity_code"],
                "currency": doc["currency"], "run_id": doc.get("run_id"), "_source_file": key}
        for g in doc.get("groups_of_contracts", []):
            rows.append({**base, **g})
        entity_rows.append({**base, **doc.get("entity_results", {})})
    gocs = pd.DataFrame(rows)
    ents = pd.DataFrame(entity_rows)
    for df in (gocs, ents):
        if len(df):
            df["valuation_date"] = pd.to_datetime(df["valuation_date"]).dt.date
    for c in AMOUNT_COLUMNS_IFRS17:
        if c in gocs:
            gocs[c] = pd.to_numeric(gocs[c], errors="coerce").astype("float64")
    for c in ("cohort_year", "inforce_policy_count"):
        if c in gocs:
            gocs[c] = pd.to_numeric(gocs[c], errors="coerce").astype("Int64")
    return gocs, ents, len(docs)


def solvency_frames(keys):
    docs = newest_per(keys, read_many([k for k, _ in keys]), lambda d: (d["valuation_date"], d["entity_code"]))
    of, scr, mcr, mov = [], [], [], []
    for key, doc in docs:
        base = {"valuation_date": doc["valuation_date"], "entity_code": doc["entity_code"],
                "currency": doc["currency"], "run_id": doc.get("run_id"), "_source_file": key}
        of += [{**base, **x} for x in doc.get("own_funds", [])]
        scr += [{**base, **x} for x in doc.get("scr", [])]
        mov += [{**base, **x} for x in doc.get("own_funds_movement", [])]
        m = doc.get("mcr", {})
        bs = doc.get("balance_sheet", {})
        mcr.append({**base, "linear_mcr": m.get("linear_mcr"), "absolute_floor": m.get("absolute_floor"),
                    "total_assets": bs.get("total_assets"), "technical_provisions": bs.get("technical_provisions")})
    frames = [pd.DataFrame(x) for x in (of, scr, mcr, mov)]
    for df in frames:
        if len(df):
            df["valuation_date"] = pd.to_datetime(df["valuation_date"]).dt.date
            for c in ("amount", "linear_mcr", "absolute_floor", "total_assets", "technical_provisions"):
                if c in df:
                    df[c] = pd.to_numeric(df[c], errors="coerce").astype("float64")
    return (*frames, len(docs))


def market_frames(keys):
    docs = read_many([k for k, _ in keys])
    fx = pd.DataFrame([{**r, "_source_file": k} for k, d in docs for r in d.get("fx_rates", [])])
    yc = pd.DataFrame([{**r, "_source_file": k} for k, d in docs for r in d.get("yield_curves", [])])
    if len(fx):
        fx["rate_date"] = pd.to_datetime(fx["rate_date"]).dt.date
        fx["rate"] = fx["rate"].astype("float64")
        fx = fx.drop_duplicates(["rate_date", "from_currency", "to_currency"], keep="last")
    if len(yc):
        yc["curve_date"] = pd.to_datetime(yc["curve_date"]).dt.date
        yc["spot_rate"] = yc["spot_rate"].astype("float64")
        yc["tenor_years"] = yc["tenor_years"].astype("int32")
        yc = yc.drop_duplicates(["curve_date", "currency", "tenor_years"], keep="last")
    return fx, yc, len(docs)


def write(df, table, partition_cols=None):
    if df is None or not len(df):
        logger.warning("No rows for %s; table left unchanged", table)
        return 0
    df = df.assign(_processed_at=datetime.now(timezone.utc).replace(tzinfo=None))
    wr.s3.to_parquet(
        df=df,
        path=f"s3://{SILVER_BUCKET}/{SILVER_PREFIX}{table}/",
        dataset=True,
        database=GLUE_DB,
        table=table,
        mode="overwrite",
        partition_cols=partition_cols,
        schema_evolution=True,
        compression="snappy",
    )
    logger.info("Wrote %d rows to %s.%s", len(df), GLUE_DB, table)
    return len(df)


def lambda_handler(event, context):
    tables, errors, processed = {}, [], 0

    steps = [
        ("ifrs17", lambda: ifrs17_frames(list_json(f"{VALUATION_PREFIX}ifrs17/"))),
        ("solvency2", lambda: solvency_frames(list_json(f"{VALUATION_PREFIX}solvency2/"))),
        ("market_data", lambda: market_frames(list_json(MARKET_PREFIX))),
    ]
    for name, load in steps:
        try:
            frames = load()
            processed += frames[-1]
            if name == "ifrs17":
                tables["ifrs17_measurement"] = write(frames[0], "ifrs17_measurement", ["entity_code"])
                tables["entity_financials"] = write(frames[1], "entity_financials")
            elif name == "solvency2":
                for df, table in zip(frames[:4], ["sii_own_funds", "sii_scr", "sii_mcr_inputs",
                                                  "sii_own_funds_movements"]):
                    tables[table] = write(df, table)
            else:
                tables["fx_rates"] = write(frames[0], "fx_rates")
                tables["yield_curves"] = write(frames[1], "yield_curves")
        except Exception as exc:  # noqa: BLE001 - report every failure, keep going
            logger.exception("Step %s failed", name)
            errors.append({"step": name, "error": str(exc)})

    try:
        ents = read_json(f"{REFERENCE_PREFIX}entities.json")["entities"]
        prods = read_json(f"{REFERENCE_PREFIX}products.json")["products"]
        tables["ref_entities"] = write(pd.DataFrame(ents).assign(_source_file="entities.json"), "ref_entities")
        tables["ref_products"] = write(pd.DataFrame(prods).assign(_source_file="products.json"), "ref_products")
        processed += 2
    except Exception as exc:  # noqa: BLE001
        logger.exception("Reference data failed")
        errors.append({"step": "reference", "error": str(exc)})

    if errors and SNS_TOPIC:
        sns.publish(TopicArn=SNS_TOPIC, Subject="[Actuarial Pipeline] Silver JSON transform failed",
                    Message=json.dumps(errors, indent=2))

    return {"processed_count": processed, "error_count": len(errors), "tables": tables, "errors": errors}
