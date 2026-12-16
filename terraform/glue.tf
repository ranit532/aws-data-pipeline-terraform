############################################
# Glue Data Catalog
############################################
resource "aws_glue_catalog_database" "this" {
  for_each    = local.glue_databases
  name        = each.value
  description = "${title(each.key)} layer of ${local.name}"
}

# Crawler exposes the raw Kaggle CSV backfill as bronze.raw_statistics so it can be
# explored in Athena. The Bronze->Silver job reads S3 directly and doesn't depend on it.
resource "aws_glue_crawler" "bronze_raw_statistics" {
  name          = "${local.name}-bronze-raw-statistics"
  role          = aws_iam_role.glue.arn
  database_name = aws_glue_catalog_database.this["bronze"].name

  s3_target {
    path = "s3://${aws_s3_bucket.this["bronze"].id}/${local.prefixes.raw_statistics_csv}"
  }

  schema_change_policy {
    update_behavior = "UPDATE_IN_DATABASE"
    delete_behavior = "LOG"
  }

  configuration = jsonencode({
    Version  = 1.0
    Grouping = { TableGroupingPolicy = "CombineCompatibleSchemas" }
  })
}

############################################
# Glue Spark jobs
############################################
locals {
  glue_common_args = {
    "--job-language"                     = "python"
    "--enable-glue-datacatalog"          = "true"
    "--enable-metrics"                   = "true"
    "--enable-continuous-cloudwatch-log" = "true"
    "--enable-job-insights"              = "true"
    "--TempDir"                          = "s3://${aws_s3_bucket.this["script"].id}/glue_temp/"
  }

  glue_jobs = {
    bronze_to_silver = {
      script = aws_s3_object.glue_scripts["bronze_to_silver"]
      args = {
        "--bronze_bucket"      = aws_s3_bucket.this["bronze"].id
        "--raw_csv_prefix"     = local.prefixes.raw_statistics_csv
        "--raw_api_prefix"     = local.prefixes.raw_statistics_api
        "--processing_regions" = join(",", var.processing_regions)
        "--silver_bucket"      = aws_s3_bucket.this["silver"].id
        "--silver_prefix"      = local.prefixes.silver_statistics
        "--silver_database"    = aws_glue_catalog_database.this["silver"].name
        "--silver_table"       = local.silver_tables.statistics
      }
    }
    silver_to_gold = {
      script = aws_s3_object.glue_scripts["silver_to_gold"]
      args = {
        "--silver_database"  = aws_glue_catalog_database.this["silver"].name
        "--statistics_table" = local.silver_tables.statistics
        "--reference_table"  = local.silver_tables.reference
        "--gold_bucket"      = aws_s3_bucket.this["gold"].id
        "--gold_database"    = aws_glue_catalog_database.this["gold"].name
      }
    }
  }
}

resource "aws_glue_job" "this" {
  for_each = local.glue_jobs

  name              = local.glue_job_names[each.key]
  role_arn          = aws_iam_role.glue.arn
  glue_version      = var.glue_version
  worker_type       = var.glue_worker_type
  number_of_workers = var.glue_number_of_workers
  timeout           = var.glue_timeout_minutes
  max_retries       = 0

  command {
    name            = "glueetl"
    python_version  = "3"
    script_location = "s3://${each.value.script.bucket}/${each.value.script.key}"
  }

  default_arguments = merge(local.glue_common_args, each.value.args)

  execution_property {
    max_concurrent_runs = 1
  }
}
