############################################
# Lambda functions (code packaged from src/lambdas/*)
############################################
locals {
  lambdas = {
    ingestion = {
      name        = local.lambda_names.ingestion
      source_dir  = "${path.module}/../src/lambdas/youtube_ingestion"
      role_arn    = aws_iam_role.ingestion.arn
      timeout     = 300
      memory_size = 256
      layers      = []
      environment = {
        S3_BUCKET_BRONZE      = aws_s3_bucket.this["bronze"].id
        RAW_STATISTICS_PREFIX = local.prefixes.raw_statistics_api
        RAW_REFERENCE_PREFIX  = local.prefixes.raw_reference
        YOUTUBE_REGIONS       = join(",", var.youtube_regions)
        YOUTUBE_API_SECRET_ID = aws_secretsmanager_secret.youtube_api_key.arn
        SNS_ALERT_TOPIC_ARN   = aws_sns_topic.alerts.arn
      }
    }
    json_to_parquet = {
      name        = local.lambda_names.json_to_parquet
      source_dir  = "${path.module}/../src/lambdas/json_to_parquet"
      role_arn    = aws_iam_role.json_to_parquet.arn
      timeout     = 300
      memory_size = 512
      layers      = [local.aws_sdk_pandas_layer_arn]
      environment = {
        S3_BUCKET_BRONZE     = aws_s3_bucket.this["bronze"].id
        RAW_REFERENCE_PREFIX = local.prefixes.raw_reference
        S3_BUCKET_SILVER     = aws_s3_bucket.this["silver"].id
        SILVER_PREFIX        = local.prefixes.silver_reference
        GLUE_DB_SILVER       = aws_glue_catalog_database.this["silver"].name
        GLUE_TABLE_REFERENCE = local.silver_tables.reference
        SNS_ALERT_TOPIC_ARN  = aws_sns_topic.alerts.arn
      }
    }
    data_quality = {
      name        = local.lambda_names.data_quality
      source_dir  = "${path.module}/../src/lambdas/data_quality"
      role_arn    = aws_iam_role.data_quality.arn
      timeout     = 300
      memory_size = 512
      layers      = [local.aws_sdk_pandas_layer_arn]
      environment = {
        ATHENA_WORKGROUP    = aws_athena_workgroup.pipeline.name
        GLUE_DB_SILVER      = aws_glue_catalog_database.this["silver"].name
        DQ_MIN_ROW_COUNT    = tostring(var.dq_min_row_count)
        DQ_MAX_NULL_PERCENT = tostring(var.dq_max_null_percent)
        SNS_ALERT_TOPIC_ARN = aws_sns_topic.alerts.arn
      }
    }
  }
}

data "archive_file" "lambda" {
  for_each    = local.lambdas
  type        = "zip"
  source_dir  = each.value.source_dir
  output_path = "${path.module}/build/${each.key}.zip"
  excludes    = ["__pycache__"]
}

resource "aws_cloudwatch_log_group" "lambda" {
  for_each          = local.lambda_names
  name              = "/aws/lambda/${each.value}"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.pipeline.arn
}

resource "aws_lambda_function" "this" {
  for_each = local.lambdas

  function_name    = each.value.name
  role             = each.value.role_arn
  runtime          = var.lambda_runtime
  handler          = "lambda_function.lambda_handler"
  architectures    = ["x86_64"]
  filename         = data.archive_file.lambda[each.key].output_path
  source_code_hash = data.archive_file.lambda[each.key].output_base64sha256
  timeout          = each.value.timeout
  memory_size      = each.value.memory_size
  layers           = each.value.layers
  kms_key_arn      = aws_kms_key.pipeline.arn

  environment {
    variables = each.value.environment
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.lambda[each.key].name
  }

  depends_on = [
    aws_iam_role_policy.ingestion,
    aws_iam_role_policy.json_to_parquet,
    aws_iam_role_policy.data_quality,
  ]
}
