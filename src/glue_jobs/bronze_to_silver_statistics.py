"""
Glue job: Bronze -> Silver (trending video statistics).

Sources (both optional, at least one must have data):
  * Kaggle CSV backfill : s3://<bronze>/<raw_csv_prefix>region=<r>/<R>videos.csv
  * YouTube API JSON    : s3://<bronze>/<raw_api_prefix>region=<r>/date=.../hour=.../*.json

Steps: read -> unify both formats into one schema -> cleanse & type -> derive
metrics (like_ratio, engagement_rate) -> deduplicate -> log DQ warnings ->
full refresh of the Silver table (Parquet/Snappy, partitioned by region,
registered in the Glue catalog). A full refresh makes reruns idempotent.

Job arguments (all set as Glue default arguments by Terraform):
  --bronze_bucket --raw_csv_prefix --raw_api_prefix --processing_regions
  --silver_bucket --silver_prefix --silver_database --silver_table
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
from pyspark.sql.types import BooleanType, LongType, StringType, StructType, TimestampType

args = getResolvedOptions(sys.argv, [
    "JOB_NAME", "bronze_bucket", "raw_csv_prefix", "raw_api_prefix", "processing_regions",
    "silver_bucket", "silver_prefix", "silver_database", "silver_table",
])

sc = SparkContext()
glue = GlueContext(sc)
spark = glue.spark_session
job = Job(glue)
job.init(args["JOB_NAME"], args)
log = glue.get_logger()

BRONZE = args["bronze_bucket"]
REGIONS = [r.strip().lower() for r in args["processing_regions"].split(",") if r.strip()]
SILVER_PATH = f"s3://{args['silver_bucket']}/{args['silver_prefix']}"
s3 = boto3.client("s3")

SILVER_COLUMNS = [
    ("video_id", StringType()), ("trending_date", StringType()), ("title", StringType()),
    ("channel_title", StringType()), ("category_id", LongType()), ("publish_time", StringType()),
    ("tags", StringType()), ("views", LongType()), ("likes", LongType()), ("dislikes", LongType()),
    ("comment_count", LongType()), ("thumbnail_link", StringType()), ("comments_disabled", BooleanType()),
    ("ratings_disabled", BooleanType()), ("video_error_or_removed", BooleanType()),
    ("description", StringType()), ("region", StringType()), ("_source", StringType()),
    ("_source_ts", TimestampType()),
]


def existing_region_paths(prefix):
    """S3 paths for the configured regions that actually contain objects."""
    paths = []
    for region in REGIONS:
        region_prefix = f"{prefix}region={region}/"
        if s3.list_objects_v2(Bucket=BRONZE, Prefix=region_prefix, MaxKeys=1).get("KeyCount", 0):
            paths.append(f"s3://{BRONZE}/{region_prefix}")
    return paths


def has_field(schema, dotted):
    node = schema
    for part in dotted.split("."):
        if not isinstance(node, StructType) or part not in node.fieldNames():
            return False
        node = node[part].dataType
    return True


def col_or_null(df, dotted, dtype):
    return F.col(dotted).cast(dtype) if has_field(df.schema, dotted) else F.lit(None).cast(dtype)


def conform(df):
    return df.select([F.col(name).cast(dtype).alias(name) for name, dtype in SILVER_COLUMNS])


def read_kaggle_csv():
    paths = existing_region_paths(args["raw_csv_prefix"])
    if not paths:
        log.info("No Kaggle CSV backfill found for configured regions")
        return None
    log.info(f"Reading Kaggle CSV from {paths}")
    df = (
        spark.read.option("header", True).option("multiLine", True)
        .option("quote", '"').option("escape", '"').option("mode", "PERMISSIVE")
        .option("basePath", f"s3://{BRONZE}/{args['raw_csv_prefix']}")
        .csv(paths)
    )
    return conform(
        df.withColumn("_source", F.lit("kaggle_csv"))
          .withColumn("_source_ts", F.lit(None).cast(TimestampType()))
    )


def read_api_json():
    paths = existing_region_paths(args["raw_api_prefix"])
    if not paths:
        log.info("No YouTube API JSON found for configured regions")
        return None
    log.info(f"Reading YouTube API JSON from {paths}")
    raw = (
        spark.read.option("multiLine", True)
        .option("basePath", f"s3://{BRONZE}/{args['raw_api_prefix']}")
        .json(paths)
    )
    if not has_field(raw.schema, "items"):
        return None

    items = raw.select(
        F.explode("items").alias("item"),
        F.col("region").cast(StringType()).alias("region"),
        F.to_timestamp("_pipeline_metadata.ingestion_timestamp").alias("_source_ts"),
    )
    tags = (
        F.concat_ws("|", F.col("item.snippet.tags"))
        if has_field(items.schema, "item.snippet.tags") else F.lit(None).cast(StringType())
    )
    df = items.select(
        F.col("item.id").alias("video_id"),
        F.date_format("_source_ts", "yy.dd.MM").alias("trending_date"),
        col_or_null(items, "item.snippet.title", StringType()).alias("title"),
        col_or_null(items, "item.snippet.channelTitle", StringType()).alias("channel_title"),
        col_or_null(items, "item.snippet.categoryId", LongType()).alias("category_id"),
        col_or_null(items, "item.snippet.publishedAt", StringType()).alias("publish_time"),
        tags.alias("tags"),
        col_or_null(items, "item.statistics.viewCount", LongType()).alias("views"),
        col_or_null(items, "item.statistics.likeCount", LongType()).alias("likes"),
        F.lit(None).cast(LongType()).alias("dislikes"),  # no longer exposed by the API
        col_or_null(items, "item.statistics.commentCount", LongType()).alias("comment_count"),
        col_or_null(items, "item.snippet.thumbnails.default.url", StringType()).alias("thumbnail_link"),
        # The API omits commentCount / likeCount when comments / ratings are disabled.
        col_or_null(items, "item.statistics.commentCount", LongType()).isNull().alias("comments_disabled"),
        col_or_null(items, "item.statistics.likeCount", LongType()).isNull().alias("ratings_disabled"),
        F.lit(False).alias("video_error_or_removed"),
        col_or_null(items, "item.snippet.description", StringType()).alias("description"),
        F.col("region"),
        F.lit("youtube_api").alias("_source"),
        F.col("_source_ts"),
    )
    return conform(df)


# ── 1. Read ──────────────────────────────────────────────────────────────────
frames = [f for f in (read_kaggle_csv(), read_api_json()) if f is not None]
if not frames:
    raise RuntimeError(
        "Bronze has no data for regions "
        f"{REGIONS}. Upload the Kaggle backfill (scripts/upload_sample_data.sh) or set a YouTube API key."
    )
df = frames[0]
for extra in frames[1:]:
    df = df.unionByName(extra)

# ── 2. Cleanse ───────────────────────────────────────────────────────────────
df = (
    df.filter(F.col("video_id").isNotNull() & (F.trim("video_id") != "") & (F.col("video_id") != "#NAME?"))
      .withColumn("region", F.lower(F.trim("region")))
      .withColumn(
          "trending_date_parsed",
          F.when(F.col("trending_date").rlike(r"^\d{2}\.\d{2}\.\d{2}$"), F.to_date("trending_date", "yy.dd.MM"))
           .otherwise(F.to_date("trending_date")),
      )
      .filter(F.col("trending_date_parsed").isNotNull())
)
for c in ["views", "likes", "dislikes", "comment_count"]:
    df = df.withColumn(c, F.coalesce(F.col(c), F.lit(0).cast(LongType())))

# ── 3. Derived metrics ───────────────────────────────────────────────────────
views_positive = F.col("views") > 0
df = (
    df.withColumn("like_ratio",
                  F.when(views_positive, F.round(F.col("likes") / F.col("views") * 100, 4)).otherwise(F.lit(0.0)))
      .withColumn("engagement_rate",
                  F.when(views_positive,
                         F.round((F.col("likes") + F.col("dislikes") + F.col("comment_count")) / F.col("views") * 100, 4))
                   .otherwise(F.lit(0.0)))
      .withColumn("_processed_at", F.current_timestamp())
      .withColumn("_job_name", F.lit(args["JOB_NAME"]))
)

# ── 4. Deduplicate: one row per video / region / trending day ───────────────
# Prefer the latest API snapshot of the day, then the highest view count.
w = Window.partitionBy("video_id", "region", "trending_date_parsed").orderBy(
    F.col("_source_ts").desc_nulls_last(), F.col("views").desc()
)
df = df.withColumn("_rn", F.row_number().over(w)).filter("_rn = 1").drop("_rn").cache()
clean_count = df.count()
log.info(f"Silver rows after cleansing and dedup: {clean_count}")

# ── 5. DQ warnings (the hard gate is the DQ Lambda) ──────────────────────────
for c in ["title", "channel_title"]:
    nulls = df.filter(F.col(c).isNull()).count()
    if nulls:
        log.warn(f"DQ WARNING: {c} has {nulls} nulls")

# ── 6. Full refresh of the Silver table ─────────────────────────────────────
glue.purge_s3_path(SILVER_PATH, {"retentionPeriod": 0})
sink = glue.getSink(
    connection_type="s3",
    path=SILVER_PATH,
    enableUpdateCatalog=True,
    updateBehavior="UPDATE_IN_DATABASE",
    partitionKeys=["region"],
)
sink.setCatalogInfo(catalogDatabase=args["silver_database"], catalogTableName=args["silver_table"])
sink.setFormat("glueparquet", compression="snappy")
sink.writeFrame(DynamicFrame.fromDF(df, glue, "silver_statistics"))
log.info(f"Wrote {clean_count} rows to {SILVER_PATH}")

job.commit()
