data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}
data "aws_region" "current" {}

# Random suffix keeps bucket names globally unique without exposing the account ID.
resource "random_id" "suffix" {
  byte_length = 3
}

locals {
  name       = "${var.project_name}-${var.environment}"
  account_id = data.aws_caller_identity.current.account_id
  partition  = data.aws_partition.current.partition
  region     = data.aws_region.current.name
  suffix     = random_id.suffix.hex

  # Glue / Athena identifiers must use underscores.
  db_prefix = replace(var.project_name, "-", "_")

  buckets = {
    bronze = "${var.project_name}-bronze-${local.region}-${var.environment}-${local.suffix}"
    silver = "${var.project_name}-silver-${local.region}-${var.environment}-${local.suffix}"
    gold   = "${var.project_name}-gold-${local.region}-${var.environment}-${local.suffix}"
    script = "${var.project_name}-script-${local.region}-${var.environment}-${local.suffix}"
    athena = "${var.project_name}-athena-${local.region}-${var.environment}-${local.suffix}"
  }

  glue_databases = {
    bronze = "${local.db_prefix}_bronze_${var.environment}"
    silver = "${local.db_prefix}_silver_${var.environment}"
    gold   = "${local.db_prefix}_gold_${var.environment}"
  }

  # S3 key prefixes (Hive-style partitions underneath)
  prefixes = {
    raw_statistics_csv = "youtube/raw_statistics/"                # Kaggle CSV backfill: region=xx/
    raw_statistics_api = "youtube/raw_statistics_api/"            # Live API JSON: region=xx/date=/hour=/
    raw_reference      = "youtube/raw_statistics_reference_data/" # Category JSON: region=xx/
    silver_statistics  = "youtube/statistics/"
    silver_reference   = "youtube/reference_data/"
  }

  silver_tables = {
    statistics = "clean_statistics"
    reference  = "clean_reference_data"
  }

  lambda_names = {
    ingestion       = "${local.name}-youtube-ingestion"
    json_to_parquet = "${local.name}-json-to-parquet"
    data_quality    = "${local.name}-data-quality"
  }

  glue_job_names = {
    bronze_to_silver = "${local.name}-bronze-to-silver"
    silver_to_gold   = "${local.name}-silver-to-gold"
  }

  aws_sdk_pandas_layer_arn = coalesce(
    var.aws_sdk_pandas_layer_arn,
    "arn:${local.partition}:lambda:${local.region}:336392948345:layer:AWSSDKPandas-Python312:${var.aws_sdk_pandas_layer_version}",
  )
}
