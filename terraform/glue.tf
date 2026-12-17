############################################
# Glue Data Catalog
############################################
resource "aws_glue_catalog_database" "this" {
  for_each    = local.glue_databases
  name        = each.value
  description = "${title(each.key)} layer of ${local.name}"
}

# The crawler catalogs the raw CSV extracts as bronze.raw_<table> so analysts can
# query Bronze in Athena (reconciliations, lineage checks). It runs in parallel with
# the Bronze -> Silver job; the job reads S3 directly and doesn't depend on it.
resource "aws_glue_crawler" "bronze_raw" {
  name          = "${local.name}-bronze-raw-extracts"
  role          = aws_iam_role.glue.arn
  database_name = aws_glue_catalog_database.this["bronze"].name
  table_prefix  = "raw_"

  dynamic "s3_target" {
    for_each = local.raw_tables
    content {
      path = "s3://${aws_s3_bucket.this["bronze"].id}/${local.prefixes.raw}${s3_target.value}/"
    }
  }

  # "Crawl new folders only" requires LOG for both behaviours; tables are created
  # on the first run and new partition folders (e.g. entity=UPLOADS) are added.
  schema_change_policy {
    update_behavior = "LOG"
    delete_behavior = "LOG"
  }

  recrawl_policy {
    recrawl_behavior = "CRAWL_NEW_FOLDERS_ONLY"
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
        "--bronze_bucket"   = aws_s3_bucket.this["bronze"].id
        "--raw_prefix"      = local.prefixes.raw
        "--feed_prefix"     = local.prefixes.feed
        "--silver_bucket"   = aws_s3_bucket.this["silver"].id
        "--silver_prefix"   = local.prefixes.silver
        "--silver_database" = aws_glue_catalog_database.this["silver"].name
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
