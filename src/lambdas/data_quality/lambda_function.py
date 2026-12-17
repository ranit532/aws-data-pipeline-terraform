"""
Lambda: data quality gate over the Silver layer of the Actuarial Data Platform.

Runs after Bronze -> Silver and before the Gold (dbt) build. Gold is only
rebuilt when every check passes. Every check is one aggregate Athena query over
the full table (no sampling), and the messages contain only counts and column
names, never row values.

Generic checks, per table
  row_count   - at least DQ_MIN_ROW_COUNT rows
  null_pct    - each critical column at most DQ_MAX_NULL_PERCENT % null
  freshness   - newest _processed_at within FRESHNESS_HOURS

Actuarial controls
  csm_rollforward      - opening + new business + accretion + changes - release = closing (per group, 1.00 tolerance)
  csm_continuity       - this quarter's opening CSM = last quarter's closing CSM
  premium_ref_integrity - premium transactions point at a known policy (<= 0.1% orphans)
  payment_ref_integrity - claim payments point at a known claim (<= 0.1% orphans)
  transaction_types    - only WRITTEN, COLLECTED and REVERSAL
  sum_assured_sign     - no negative sums assured
  own_funds_tiers      - only the five Solvency II tier codes
  scr_positive         - the SCR of every entity and quarter is positive
  fx_coverage          - every EUR valuation date has an EUR->GBP rate within 5 days

Event (sent by Step Functions): {"database": "<silver db>"}
Returns {"quality_passed": bool, "checks_passed": int, "checks_total": int, "details": [...]}.
"""

import json
import logging
import os
import re

import awswrangler as wr
import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)

sns = boto3.client("sns")

WORKGROUP = os.environ["ATHENA_WORKGROUP"]
DEFAULT_DB = os.environ.get("GLUE_DB_SILVER", "")
SNS_TOPIC = os.environ.get("SNS_ALERT_TOPIC_ARN", "")
MIN_ROW_COUNT = int(os.environ.get("DQ_MIN_ROW_COUNT", "10"))
MAX_NULL_PCT = float(os.environ.get("DQ_MAX_NULL_PERCENT", "5"))
FRESHNESS_HOURS = int(os.environ.get("DQ_FRESHNESS_HOURS", "48"))
IDENTIFIER = re.compile(r"^[A-Za-z0-9_]+$")

CRITICAL_COLUMNS = {
    "policies": ["policy_id", "entity_code", "product_code", "group_of_contracts_id", "inception_date",
                 "annual_premium"],
    "premium_transactions": ["transaction_id", "policy_id", "transaction_date", "transaction_type", "amount"],
    "claims": ["claim_id", "policy_id", "loss_date", "status"],
    "claim_payments": ["payment_id", "claim_id", "payment_date", "amount"],
    "expenses": ["entity_code", "period_month", "expense_type", "amount"],
    "ifrs17_measurement": ["group_of_contracts_id", "valuation_date", "measurement_model", "csm_closing"],
    "sii_own_funds": ["entity_code", "valuation_date", "tier", "amount"],
    "sii_scr": ["entity_code", "valuation_date", "module", "amount"],
    "fx_rates": ["rate_date", "from_currency", "rate"],
}

CONTROLS = {
    "csm_rollforward": ("""
        SELECT count(*) AS failures FROM ifrs17_measurement
        WHERE abs(csm_opening + csm_new_business + csm_interest_accretion + csm_changes_in_estimates
                  - csm_release - csm_closing) > 1.0""", "failures", 0),
    "csm_continuity": ("""
        SELECT count(*) AS failures FROM (
          SELECT csm_opening,
                 lag(csm_closing) OVER (PARTITION BY group_of_contracts_id ORDER BY valuation_date) AS prev_closing
          FROM ifrs17_measurement)
        WHERE prev_closing IS NOT NULL AND abs(csm_opening - prev_closing) > 1.0""", "failures", 0),
    "premium_ref_integrity": ("""
        SELECT 100.0 * count_if(p.policy_id IS NULL) / greatest(count(*), 1) AS orphan_pct
        FROM premium_transactions t LEFT JOIN (SELECT DISTINCT policy_id FROM policies) p
          ON t.policy_id = p.policy_id""", "orphan_pct", 0.1),
    "payment_ref_integrity": ("""
        SELECT 100.0 * count_if(c.claim_id IS NULL) / greatest(count(*), 1) AS orphan_pct
        FROM claim_payments p LEFT JOIN (SELECT DISTINCT claim_id FROM claims) c
          ON p.claim_id = c.claim_id""", "orphan_pct", 0.1),
    "transaction_types": ("""
        SELECT count(*) AS failures FROM premium_transactions
        WHERE transaction_type NOT IN ('WRITTEN', 'COLLECTED', 'REVERSAL')""", "failures", 0),
    "sum_assured_sign": ("""
        SELECT count(*) AS failures FROM policies WHERE sum_assured < 0""", "failures", 0),
    "own_funds_tiers": ("""
        SELECT count(*) AS failures FROM sii_own_funds
        WHERE tier NOT IN ('T1_UNRESTRICTED', 'T1_RESTRICTED', 'T2', 'T3', 'DEDUCTION')""", "failures", 0),
    "scr_positive": ("""
        SELECT count(*) AS failures FROM (
          SELECT entity_code, valuation_date, sum(amount) AS scr FROM sii_scr GROUP BY 1, 2)
        WHERE scr <= 0""", "failures", 0),
    "fx_coverage": ("""
        SELECT count(*) AS failures FROM (
          SELECT DISTINCT valuation_date FROM sii_own_funds WHERE currency = 'EUR') v
        WHERE NOT EXISTS (
          SELECT 1 FROM fx_rates f
          WHERE f.from_currency = 'EUR' AND f.to_currency = 'GBP'
            AND f.rate_date BETWEEN date_add('day', -5, v.valuation_date) AND v.valuation_date)""", "failures", 0),
}


def result(check, table, passed, message, **extra):
    return {"check": check, "table": table, "passed": bool(passed), "message": message, **extra}


def query(sql, database):
    df = wr.athena.read_sql_query(sql=sql, database=database, workgroup=WORKGROUP, ctas_approach=False)
    return df.iloc[0].to_dict() if len(df) else {}


def table_checks(table, database):
    cols = CRITICAL_COLUMNS[table]
    select = ["count(*) AS row_count",
              "CAST(max(_processed_at) AS varchar) AS latest_processed",
              f"max(_processed_at) >= current_timestamp - interval '{FRESHNESS_HOURS}' hour AS is_fresh"]
    select += [f"count_if({c} IS NULL) AS nulls_{c}" for c in cols]
    row = query(f'SELECT {", ".join(select)} FROM "{table}"', database)
    n = int(row.get("row_count") or 0)
    checks = [result("row_count", table, n >= MIN_ROW_COUNT, f"{n} rows (min {MIN_ROW_COUNT})", value=n)]
    for c in cols:
        pct = 100.0 * int(row.get(f"nulls_{c}") or 0) / n if n else 0.0
        checks.append(result("null_pct", table, pct <= MAX_NULL_PCT, f"{c}: {pct:.2f}% null (max {MAX_NULL_PCT}%)",
                             column=c, value=round(pct, 3)))
    checks.append(result("freshness", table, bool(row.get("is_fresh")),
                         f"latest _processed_at={row.get('latest_processed')} (max age {FRESHNESS_HOURS}h)"))
    return checks


def lambda_handler(event, context):
    event = event or {}
    database = event.get("database") or DEFAULT_DB
    tables = event.get("tables") or list(CRITICAL_COLUMNS)
    details = []
    if not IDENTIFIER.match(database):
        details.append(result("config", database, False, "invalid database identifier"))
        tables = []

    for table in tables:
        if table not in CRITICAL_COLUMNS:
            details.append(result("config", table, False, "unknown table"))
            continue
        try:
            details.extend(table_checks(table, database))
        except Exception as exc:  # noqa: BLE001
            logger.error("Checks on %s.%s failed: %s", database, table, exc)
            details.append(result("read_table", table, False, f"query failed: {exc}"))

    if not event.get("tables"):
        for name, (sql, column, limit) in CONTROLS.items():
            try:
                value = float(query(sql, database).get(column) or 0)
                details.append(result(name, "-", value <= limit, f"{column}={value:g} (limit {limit:g})",
                                      value=value))
            except Exception as exc:  # noqa: BLE001
                logger.error("Control %s failed: %s", name, exc)
                details.append(result(name, "-", False, f"query failed: {exc}"))

    for d in details:
        logger.info("%-22s %-22s %s  %s", d["check"], d["table"], "PASS" if d["passed"] else "FAIL", d["message"])

    passed = sum(d["passed"] for d in details)
    overall = bool(details) and passed == len(details)
    logger.info("DQ summary: %d/%d passed -> %s", passed, len(details), "PASS" if overall else "FAIL")

    if not overall and SNS_TOPIC:
        sns.publish(
            TopicArn=SNS_TOPIC,
            Subject="[Actuarial Pipeline] Data quality checks FAILED",
            Message=json.dumps([d for d in details if not d["passed"]], indent=2, default=str),
        )

    return {
        "quality_passed": overall,
        "checks_passed": int(passed),
        "checks_total": len(details),
        "details": json.loads(json.dumps(details, default=str)),
    }
