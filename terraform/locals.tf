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
    raw       = "actuarial/raw/"                # CSV extracts: <table>/entity=XX/[year=YYYY/]
    feed      = "actuarial/feeds/policy_admin/" # hourly JSONL feed: entity=XX/date=/hour=/
    valuation = "actuarial/valuation/"          # IFRS 17 + Solvency II engine output (JSON)
    market    = "actuarial/market_data/"        # FX rates and yield curves (JSON)
    reference = "actuarial/reference/"          # entities, products, policy id ranges (JSON)
    silver    = "actuarial/"                    # Silver Parquet tables: actuarial/<table>/
    dbt_gold  = "dbt/"                          # Gold tables written by dbt
    dbt_code  = "dbt_project/"                  # dbt project zip read by CodeBuild
    landing   = "landing/"                      # uploads land here: landing/<table>/<file>.csv[.gz]
    rejected  = "rejected/"                     # uploads that failed validation
  }

  # Bronze CSV extracts the crawler catalogs for ad-hoc exploration in Athena.
  raw_tables = ["policies", "premium_transactions", "claims", "claim_payments", "expenses"]

  lambda_names = {
    policy_admin_feed = "${local.name}-policy-admin-feed"
    json_to_parquet   = "${local.name}-valuation-json-to-parquet"
    data_quality      = "${local.name}-data-quality"
    upload_intake     = "${local.name}-upload-intake"
  }

  glue_job_names = {
    bronze_to_silver = "${local.name}-bronze-to-silver"
  }

  dbt_project_name = "${local.name}-dbt-gold"

  aws_sdk_pandas_layer_arn = coalesce(
    var.aws_sdk_pandas_layer_arn,
    "arn:${local.partition}:lambda:${local.region}:336392948345:layer:AWSSDKPandas-Python312:${var.aws_sdk_pandas_layer_version}",
  )
}
