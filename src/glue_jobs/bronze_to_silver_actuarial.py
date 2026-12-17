"""
Glue job: Bronze -> Silver for the policy administration, claims and finance data.

Sources (Bronze)
  * CSV extracts (gzipped), the historical backfill:
      actuarial/raw/{policies,premium_transactions,claims,claim_payments,expenses}/entity=<E>/...
  * The recurring policy admin feed (gzipped JSON Lines, one record per line):
      actuarial/feeds/policy_admin/entity=<E>/date=.../hour=.../*.jsonl.gz

Steps per table: read both sources with an explicit schema -> conform to one
schema -> cleanse (trim, upper-case codes, drop rows without keys) -> derive
columns -> deduplicate (the newest version of a record wins) -> log DQ warnings
-> full refresh of the Silver table (Parquet/Snappy, partitioned, registered in
the Glue catalog). A full refresh makes reruns idempotent.

Silver tables
  policies              partitioned by entity_code
  premium_transactions  partitioned by entity_code, transaction_year
  claims                partitioned by entity_code
  claim_payments        partitioned by entity_code, payment_year
  expenses              partitioned by entity_code

Job arguments (Glue default arguments set by Terraform):
  --bronze_bucket --raw_prefix --feed_prefix --silver_bucket --silver_prefix --silver_database
"""

import sys

import boto3
from awsglue.context import GlueContext
from awsglue.dynamicframe import DynamicFrame
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.context import SparkContext
from pyspark.sql import Window
from pyspark.sql import functions as F
from pyspark.sql.types import (BooleanType, DateType, DoubleType, IntegerType, LongType, StringType, StructField,
                               StructType, TimestampType)

args = getResolvedOptions(sys.argv, [
    "JOB_NAME", "bronze_bucket", "raw_prefix", "feed_prefix", "silver_bucket", "silver_prefix", "silver_database",
])

sc = SparkContext()
glue = GlueContext(sc)
spark = glue.spark_session
job = Job(glue)
job.init(args["JOB_NAME"], args)
log = glue.get_logger()
s3 = boto3.client("s3")

BRONZE = args["bronze_bucket"]
RAW = args["raw_prefix"]
FEED = args["feed_prefix"]
SILVER_ROOT = f"s3://{args['silver_bucket']}/{args['silver_prefix']}"


def schema(*fields):
    return StructType([StructField(name, dtype, True) for name, dtype in fields])


S, D, B, DB, I, L = StringType(), DateType(), BooleanType(), DoubleType(), IntegerType(), LongType()

SCHEMAS = {
    "policies": schema(
        ("policy_id", S), ("entity_code", S), ("product_code", S), ("portfolio_id", S),
        ("group_of_contracts_id", S), ("cohort_year", I), ("profitability_group", S), ("measurement_model", S),
        ("inception_date", D), ("expiry_date", D), ("premium_frequency", S), ("annual_premium", DB),
        ("sum_assured", DB), ("currency", S), ("policyholder_age", I), ("gender", S), ("smoker", B),
        ("distribution_channel", S), ("status", S), ("status_date", D)),
    "premium_transactions": schema(
        ("transaction_id", L), ("policy_id", S), ("entity_code", S), ("transaction_date", D),
        ("transaction_type", S), ("amount", DB), ("payment_method", S), ("currency", S)),
    "claims": schema(
        ("claim_id", S), ("policy_id", S), ("entity_code", S), ("product_code", S), ("loss_date", D),
        ("reported_date", D), ("claim_type", S), ("status", S), ("case_reserve", DB), ("paid_to_date", DB),
        ("closed_date", D), ("currency", S)),
    "claim_payments": schema(
        ("payment_id", L), ("claim_id", S), ("entity_code", S), ("payment_date", D), ("amount", DB),
        ("payment_type", S), ("currency", S)),
    "expenses": schema(
        ("expense_id", S), ("entity_code", S), ("product_code", S), ("period_month", S), ("expense_type", S),
        ("is_attributable", B), ("amount", DB), ("cost_centre", S), ("currency", S)),
}
FEED_TYPES = {"policies": "policy", "premium_transactions": "premium_transaction", "claims": "claim",
              "claim_payments": "claim_payment"}
KEYS = {"policies": "policy_id", "premium_transactions": "transaction_id", "claims": "claim_id",
        "claim_payments": "payment_id", "expenses": "expense_id"}
UPPER_CODES = ["entity_code", "product_code", "transaction_type", "status", "payment_type", "expense_type",
               "currency", "measurement_model", "profitability_group", "premium_frequency", "claim_type"]


def has_objects(prefix):
    return s3.list_objects_v2(Bucket=BRONZE, Prefix=prefix, MaxKeys=1).get("KeyCount", 0) > 0


def read_csv(table):
    prefix = f"{RAW}{table}/"
    if not has_objects(prefix):
        return None
    df = (spark.read.option("header", True).option("mode", "PERMISSIVE").option("dateFormat", "yyyy-MM-dd")
          .schema(SCHEMAS[table]).csv(f"s3://{BRONZE}/{prefix}"))
    # Drop the columns Spark derives from the entity=/year= folders; entity_code is in the file itself.
    df = df.select(*[f.name for f in SCHEMAS[table].fields])
    # The backfill is "as of" its cut-off date, so any later feed record for the same key wins.
    # Validated uploads (entity=UPLOADS/upload_<yyyymmddTHHMMSS>Z_*.csv) carry their upload time,
    # so a corrected record in an upload replaces the backfill version.
    upload_ts = F.to_timestamp(F.regexp_extract(F.input_file_name(), r"upload_(\d{8}T\d{6})Z_", 1),
                               "yyyyMMdd'T'HHmmss")
    return (df.withColumn("_source_file", F.input_file_name())
              .withColumn("_source", F.when(upload_ts.isNotNull(), F.lit("upload_csv"))
                                      .otherwise(F.lit("extract_csv")))
              .withColumn("_source_ts", F.coalesce(upload_ts, F.to_timestamp(F.lit("2026-11-30 23:59:59")))))


_feed_cache = {}


def read_feed():
    if "df" not in _feed_cache:
        _feed_cache["df"] = (spark.read.json(f"s3://{BRONZE}/{FEED}") if has_objects(FEED) else None)
    return _feed_cache["df"]


def feed_records(table):
    raw = read_feed()
    if raw is None or table not in FEED_TYPES or "data" not in raw.columns:
        return None
    rows = raw.filter(F.col("record_type") == FEED_TYPES[table])
    data_fields = set(raw.schema["data"].dataType.fieldNames())
    cols = [(F.col(f"data.{name}").cast(dtype) if name in data_fields else F.lit(None).cast(dtype)).alias(name)
            for name, dtype in [(f.name, f.dataType) for f in SCHEMAS[table].fields]]
    return rows.select(*cols,
                       F.lit("policy_admin_feed").alias("_source"),
                       F.to_timestamp("_ingestion_timestamp").alias("_source_ts"),
                       F.input_file_name().alias("_source_file"))


def conform(df, table):
    out = df
    for name in [f.name for f in SCHEMAS[table].fields]:
        if name in UPPER_CODES:
            out = out.withColumn(name, F.upper(F.trim(F.col(name))))
        elif isinstance(SCHEMAS[table][name].dataType, StringType):
            out = out.withColumn(name, F.trim(F.col(name)))
    return out.filter(F.col(KEYS[table]).isNotNull())


def latest_version(df, table):
    """One row per business key: the newest delivery wins (feed beats extract for the same key)."""
    w = Window.partitionBy(KEYS[table]).orderBy(F.col("_source_ts").desc_nulls_last(), F.col("_source").desc())
    return df.withColumn("_rn", F.row_number().over(w)).filter("_rn = 1").drop("_rn")


def derive(df, table):
    if table == "policies":
        df = df.withColumn("policy_term_years",
                           F.round(F.months_between("expiry_date", "inception_date") / 12, 1))
    elif table == "premium_transactions":
        df = (df.withColumn("transaction_year", F.year("transaction_date"))
                .withColumn("transaction_quarter", F.concat(F.year("transaction_date").cast("string"), F.lit("Q"),
                                                            F.quarter("transaction_date").cast("string"))))
    elif table == "claims":
        df = (df.withColumn("incurred_to_date", F.col("paid_to_date") + F.coalesce("case_reserve", F.lit(0.0)))
                .withColumn("report_lag_days", F.datediff("reported_date", "loss_date")))
    elif table == "claim_payments":
        df = df.withColumn("payment_year", F.year("payment_date"))
    elif table == "expenses":
        df = df.withColumn("period_start", F.to_date(F.concat(F.col("period_month"), F.lit("-01"))))
    return df


def dq_warnings(df, table):
    key = KEYS[table]
    counts = df.agg(F.count("*").alias("rows"), F.countDistinct(key).alias("keys")).first()
    if counts["rows"] != counts["keys"]:
        log.warn(f"DQ WARNING: {table} has {counts['rows'] - counts['keys']} duplicate {key} after dedup")
    if "amount" in df.columns:
        nulls = df.filter(F.col("amount").isNull()).count()
        if nulls:
            log.warn(f"DQ WARNING: {table}.amount has {nulls} nulls")
    return counts["rows"]


def write_silver(df, table, partitions):
    path = f"{SILVER_ROOT}{table}/"
    glue.purge_s3_path(path, {"retentionPeriod": 0})
    sink = glue.getSink(connection_type="s3", path=path, enableUpdateCatalog=True,
                        updateBehavior="UPDATE_IN_DATABASE", partitionKeys=partitions)
    sink.setCatalogInfo(catalogDatabase=args["silver_database"], catalogTableName=table)
    sink.setFormat("glueparquet", compression="snappy")
    sink.writeFrame(DynamicFrame.fromDF(df, glue, f"silver_{table}"))


PARTITIONS = {
    "policies": ["entity_code"],
    "premium_transactions": ["entity_code", "transaction_year"],
    "claims": ["entity_code"],
    "claim_payments": ["entity_code", "payment_year"],
    "expenses": ["entity_code"],
}

written = {}
for table in SCHEMAS:
    frames = [f for f in (read_csv(table), feed_records(table)) if f is not None]
    if not frames:
        if table in ("policies", "premium_transactions"):
            raise RuntimeError(f"Bronze has no data for {table}. Seed the backfill (make seed) first.")
        log.warn(f"No Bronze data for {table}; skipping")
        continue
    df = frames[0]
    for extra in frames[1:]:
        df = df.unionByName(extra)
    df = conform(df, table)
    df = latest_version(df, table)
    df = (derive(df, table)
          .withColumn("_ingested_at", F.col("_source_ts"))
          .withColumn("_processed_at", F.current_timestamp())
          .withColumn("_job_name", F.lit(args["JOB_NAME"]))
          .drop("_source_ts")
          .repartition(*PARTITIONS[table])
          .cache())
    rows = dq_warnings(df, table)
    write_silver(df, table, PARTITIONS[table])
    written[table] = rows
    log.info(f"Silver {table}: {rows} rows")
    df.unpersist()

log.info(f"Bronze -> Silver complete: {written}")
job.commit()
