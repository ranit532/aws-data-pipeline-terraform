"""
Glue job: Silver -> Gold (business aggregates for Athena / QuickSight).

Reads <silver_db>.clean_statistics, enriches it with category names from
<silver_db>.clean_reference_data (if present), and fully refreshes three Gold
tables, each Parquet/Snappy, partitioned by region:

  trending_analytics  - daily totals per region (videos, views, engagement, ...)
  channel_analytics   - per channel and region, with rank_in_region by views
  category_analytics  - per category / region / day, with view_share_pct

Job arguments (Glue default arguments set by Terraform):
  --silver_database --statistics_table --reference_table --gold_bucket --gold_database
"""

import sys

from awsglue.context import GlueContext
from awsglue.dynamicframe import DynamicFrame
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.context import SparkContext
from pyspark.sql import Window
from pyspark.sql import functions as F

args = getResolvedOptions(sys.argv, [
    "JOB_NAME", "silver_database", "statistics_table", "reference_table", "gold_bucket", "gold_database",
])

sc = SparkContext()
glue = GlueContext(sc)
spark = glue.spark_session
job = Job(glue)
job.init(args["JOB_NAME"], args)
log = glue.get_logger()

SILVER_DB, GOLD_DB, GOLD_BUCKET = args["silver_database"], args["gold_database"], args["gold_bucket"]


def write_gold(df, table):
    path = f"s3://{GOLD_BUCKET}/youtube/{table}/"
    df = df.withColumn("_aggregated_at", F.current_timestamp())
    glue.purge_s3_path(path, {"retentionPeriod": 0})
    sink = glue.getSink(
        connection_type="s3",
        path=path,
        enableUpdateCatalog=True,
        updateBehavior="UPDATE_IN_DATABASE",
        partitionKeys=["region"],
    )
    sink.setCatalogInfo(catalogDatabase=GOLD_DB, catalogTableName=table)
    sink.setFormat("glueparquet", compression="snappy")
    sink.writeFrame(DynamicFrame.fromDF(df, glue, table))
    log.info(f"Gold {table}: {df.count()} rows -> {path}")


# ── Read Silver ──────────────────────────────────────────────────────────────
stats = glue.create_dynamic_frame.from_catalog(
    database=SILVER_DB, table_name=args["statistics_table"], transformation_ctx="stats"
).toDF().withColumn("category_id", F.col("category_id").cast("long"))

try:
    ref = glue.create_dynamic_frame.from_catalog(
        database=SILVER_DB, table_name=args["reference_table"], transformation_ctx="ref"
    ).toDF()
    # Category names are global; prefer the US mapping when regions disagree.
    w = Window.partitionBy("category_id").orderBy(F.when(F.col("region") == "us", 0).otherwise(1))
    categories = (
        ref.select(F.col("category_id").cast("long").alias("category_id"), "category_name", "region")
           .withColumn("_rn", F.row_number().over(w)).filter("_rn = 1")
           .select("category_id", "category_name")
    )
    stats = stats.join(F.broadcast(categories), on="category_id", how="left")
except Exception as exc:  # noqa: BLE001 - reference table may not exist yet
    log.warn(f"Reference data unavailable ({exc}); category_name will be 'Unknown'")
    stats = stats.withColumn("category_name", F.lit(None).cast("string"))

stats = stats.fillna("Unknown", subset=["category_name"]).cache()
log.info(f"Silver statistics rows: {stats.count()}")

# ── Gold 1: trending_analytics ───────────────────────────────────────────────
trending = stats.groupBy("region", "trending_date_parsed").agg(
    F.count("video_id").alias("total_videos"),
    F.sum("views").alias("total_views"),
    F.sum("likes").alias("total_likes"),
    F.sum("dislikes").alias("total_dislikes"),
    F.sum("comment_count").alias("total_comments"),
    F.round(F.avg("views"), 2).alias("avg_views_per_video"),
    F.round(F.avg("like_ratio"), 4).alias("avg_like_ratio"),
    F.round(F.avg("engagement_rate"), 4).alias("avg_engagement_rate"),
    F.max("views").alias("max_views"),
    F.countDistinct("channel_title").alias("unique_channels"),
    F.countDistinct("category_id").alias("unique_categories"),
)
write_gold(trending, "trending_analytics")

# ── Gold 2: channel_analytics ────────────────────────────────────────────────
channel = stats.groupBy("channel_title", "region").agg(
    F.countDistinct("video_id").alias("total_videos"),
    F.sum("views").alias("total_views"),
    F.sum("likes").alias("total_likes"),
    F.sum("comment_count").alias("total_comments"),
    F.round(F.avg("views"), 2).alias("avg_views_per_video"),
    F.round(F.avg("engagement_rate"), 4).alias("avg_engagement_rate"),
    F.max("views").alias("peak_views"),
    F.count("trending_date_parsed").alias("times_trending"),
    F.min("trending_date_parsed").alias("first_trending"),
    F.max("trending_date_parsed").alias("last_trending"),
    F.array_join(F.array_sort(F.collect_set("category_name")), ", ").alias("categories"),
)
channel = channel.withColumn(
    "rank_in_region", F.row_number().over(Window.partitionBy("region").orderBy(F.col("total_views").desc()))
)
write_gold(channel, "channel_analytics")

# ── Gold 3: category_analytics ───────────────────────────────────────────────
category = stats.groupBy("category_name", "category_id", "region", "trending_date_parsed").agg(
    F.count("video_id").alias("video_count"),
    F.sum("views").alias("total_views"),
    F.sum("likes").alias("total_likes"),
    F.sum("comment_count").alias("total_comments"),
    F.round(F.avg("engagement_rate"), 4).alias("avg_engagement_rate"),
    F.countDistinct("channel_title").alias("unique_channels"),
)
day = Window.partitionBy("region", "trending_date_parsed")
category = category.withColumn(
    "view_share_pct", F.round(F.col("total_views") / F.sum("total_views").over(day) * 100, 2)
)
write_gold(category, "category_analytics")

log.info("Gold layer refresh complete")
job.commit()
