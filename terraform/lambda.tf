############################################
# Lambda functions (code packaged from src/lambdas/*)
############################################
locals {
  lambdas = {
    policy_admin_feed = {
      name        = local.lambda_names.policy_admin_feed
      source_dir  = "${path.module}/../src/lambdas/policy_admin_feed"
      role_arn    = aws_iam_role.policy_admin_feed.arn
      timeout     = 300
      memory_size = 1024
      layers      = []
      environment = {
        S3_BUCKET_BRONZE    = aws_s3_bucket.this["bronze"].id
        FEED_PREFIX         = local.prefixes.feed
        MARKET_DATA_PREFIX  = local.prefixes.market
        REFERENCE_PREFIX    = local.prefixes.reference
        FEED_SCALE          = tostring(var.feed_scale)
        SNS_ALERT_TOPIC_ARN = aws_sns_topic.alerts.arn
      }
    }
    json_to_parquet = {
      name        = local.lambda_names.json_to_parquet
      source_dir  = "${path.module}/../src/lambdas/actuarial_json_to_parquet"
      role_arn    = aws_iam_role.json_to_parquet.arn
      timeout     = 900
      memory_size = 3008
      layers      = [local.aws_sdk_pandas_layer_arn]
      environment = {
        S3_BUCKET_BRONZE    = aws_s3_bucket.this["bronze"].id
        VALUATION_PREFIX    = local.prefixes.valuation
        MARKET_DATA_PREFIX  = local.prefixes.market
        REFERENCE_PREFIX    = local.prefixes.reference
        S3_BUCKET_SILVER    = aws_s3_bucket.this["silver"].id
        SILVER_PREFIX       = local.prefixes.silver
        GLUE_DB_SILVER      = aws_glue_catalog_database.this["silver"].name
        SNS_ALERT_TOPIC_ARN = aws_sns_topic.alerts.arn
      }
    }
    upload_intake = {
      name        = local.lambda_names.upload_intake
      source_dir  = "${path.module}/../src/lambdas/upload_intake"
      role_arn    = aws_iam_role.upload_intake.arn
      timeout     = 300
      memory_size = 1024
      layers      = []
      environment = {
        S3_BUCKET_BRONZE = aws_s3_bucket.this["bronze"].id
        RAW_PREFIX       = local.prefixes.raw
        LANDING_PREFIX   = local.prefixes.landing
        REJECTED_PREFIX  = local.prefixes.rejected
        MAX_UPLOAD_MB    = tostring(var.max_upload_mb)
      }
    }
    data_quality = {
      name        = local.lambda_names.data_quality
      source_dir  = "${path.module}/../src/lambdas/data_quality"
      role_arn    = aws_iam_role.data_quality.arn
      timeout     = 600
      memory_size = 512
      layers      = [local.aws_sdk_pandas_layer_arn]
      environment = {
        ATHENA_WORKGROUP    = aws_athena_workgroup.pipeline.name
        GLUE_DB_SILVER      = aws_glue_catalog_database.this["silver"].name
        DQ_MIN_ROW_COUNT    = tostring(var.dq_min_row_count)
        DQ_MAX_NULL_PERCENT = tostring(var.dq_max_null_percent)
        DQ_FRESHNESS_HOURS  = tostring(var.dq_freshness_hours)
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

  tracing_config {
    mode = "Active"
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.lambda[each.key].name
  }

  depends_on = [
    aws_iam_role_policy.policy_admin_feed,
    aws_iam_role_policy.json_to_parquet,
    aws_iam_role_policy.data_quality,
    aws_iam_role_policy.upload_intake,
    aws_iam_role_policy_attachment.lambda_xray,
  ]
}
