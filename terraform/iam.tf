############################################
# Least-privilege IAM: one role per component, scoped to exact resources.
############################################

locals {
  bucket_arns = { for k, b in aws_s3_bucket.this : k => b.arn }

  glue_catalog_arn = "arn:${local.partition}:glue:${local.region}:${local.account_id}:catalog"
  glue_db_arns     = { for k, d in local.glue_databases : k => "arn:${local.partition}:glue:${local.region}:${local.account_id}:database/${d}" }
  glue_table_arns  = { for k, d in local.glue_databases : k => "arn:${local.partition}:glue:${local.region}:${local.account_id}:table/${d}/*" }

  kms_use_actions = ["kms:Decrypt", "kms:Encrypt", "kms:GenerateDataKey*", "kms:DescribeKey"]
}

data "aws_iam_policy_document" "assume" {
  for_each = {
    lambda = "lambda.amazonaws.com"
    glue   = "glue.amazonaws.com"
    states = "states.amazonaws.com"
    events = "events.amazonaws.com"
  }

  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = [each.value]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }
}

############################################
# Lambda: YouTube ingestion
############################################
resource "aws_iam_role" "ingestion" {
  name               = "${local.lambda_names.ingestion}-role"
  assume_role_policy = data.aws_iam_policy_document.assume["lambda"].json
}

data "aws_iam_policy_document" "ingestion" {
  statement {
    sid       = "WriteBronze"
    actions   = ["s3:PutObject"]
    resources = ["${local.bucket_arns.bronze}/youtube/*"]
  }
  statement {
    sid       = "ReadApiKey"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.youtube_api_key.arn]
  }
  statement {
    sid       = "Alerts"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.alerts.arn]
  }
  statement {
    sid       = "Kms"
    actions   = local.kms_use_actions
    resources = [aws_kms_key.pipeline.arn]
  }
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.lambda["ingestion"].arn}:*"]
  }
}

resource "aws_iam_role_policy" "ingestion" {
  name   = "inline"
  role   = aws_iam_role.ingestion.id
  policy = data.aws_iam_policy_document.ingestion.json
}

############################################
# Lambda: reference JSON -> Silver Parquet
############################################
resource "aws_iam_role" "json_to_parquet" {
  name               = "${local.lambda_names.json_to_parquet}-role"
  assume_role_policy = data.aws_iam_policy_document.assume["lambda"].json
}

data "aws_iam_policy_document" "json_to_parquet" {
  statement {
    sid       = "ListBuckets"
    actions   = ["s3:ListBucket"]
    resources = [local.bucket_arns.bronze, local.bucket_arns.silver]
  }
  statement {
    sid       = "ReadBronzeReference"
    actions   = ["s3:GetObject"]
    resources = ["${local.bucket_arns.bronze}/${local.prefixes.raw_reference}*"]
  }
  statement {
    sid       = "WriteSilverReference"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${local.bucket_arns.silver}/${local.prefixes.silver_reference}*"]
  }
  statement {
    sid = "GlueCatalogSilver"
    actions = [
      "glue:GetDatabase", "glue:GetTable", "glue:GetTables", "glue:CreateTable", "glue:UpdateTable", "glue:DeleteTable",
      "glue:GetPartition", "glue:GetPartitions", "glue:CreatePartition", "glue:BatchCreatePartition",
      "glue:UpdatePartition", "glue:DeletePartition", "glue:BatchDeletePartition",
    ]
    resources = [local.glue_catalog_arn, local.glue_db_arns.silver, local.glue_table_arns.silver]
  }
  statement {
    sid       = "Alerts"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.alerts.arn]
  }
  statement {
    sid       = "Kms"
    actions   = local.kms_use_actions
    resources = [aws_kms_key.pipeline.arn]
  }
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.lambda["json_to_parquet"].arn}:*"]
  }
}

resource "aws_iam_role_policy" "json_to_parquet" {
  name   = "inline"
  role   = aws_iam_role.json_to_parquet.id
  policy = data.aws_iam_policy_document.json_to_parquet.json
}

############################################
# Lambda: data quality (Athena over Silver)
############################################
resource "aws_iam_role" "data_quality" {
  name               = "${local.lambda_names.data_quality}-role"
  assume_role_policy = data.aws_iam_policy_document.assume["lambda"].json
}

data "aws_iam_policy_document" "data_quality" {
  statement {
    sid = "Athena"
    actions = [
      "athena:StartQueryExecution", "athena:GetQueryExecution", "athena:GetQueryResults",
      "athena:StopQueryExecution", "athena:GetWorkGroup",
    ]
    resources = [aws_athena_workgroup.pipeline.arn]
  }
  statement {
    sid       = "GlueCatalogReadSilver"
    actions   = ["glue:GetDatabase", "glue:GetDatabases", "glue:GetTable", "glue:GetTables", "glue:GetPartition", "glue:GetPartitions"]
    resources = [local.glue_catalog_arn, local.glue_db_arns.silver, local.glue_table_arns.silver]
  }
  statement {
    sid       = "ReadSilver"
    actions   = ["s3:GetObject", "s3:ListBucket"]
    resources = [local.bucket_arns.silver, "${local.bucket_arns.silver}/*"]
  }
  statement {
    sid       = "AthenaResults"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:ListBucket", "s3:GetBucketLocation", "s3:AbortMultipartUpload"]
    resources = [local.bucket_arns.athena, "${local.bucket_arns.athena}/*"]
  }
  statement {
    sid       = "Alerts"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.alerts.arn]
  }
  statement {
    sid       = "Kms"
    actions   = local.kms_use_actions
    resources = [aws_kms_key.pipeline.arn]
  }
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.lambda["data_quality"].arn}:*"]
  }
}

resource "aws_iam_role_policy" "data_quality" {
  name   = "inline"
  role   = aws_iam_role.data_quality.id
  policy = data.aws_iam_policy_document.data_quality.json
}

############################################
# Glue (jobs + crawler)
############################################
resource "aws_iam_role" "glue" {
  name               = "${local.name}-glue-role"
  assume_role_policy = data.aws_iam_policy_document.assume["glue"].json
}

resource "aws_iam_role_policy_attachment" "glue_service" {
  role       = aws_iam_role.glue.name
  policy_arn = "arn:${local.partition}:iam::aws:policy/service-role/AWSGlueServiceRole"
}

data "aws_iam_policy_document" "glue" {
  statement {
    sid     = "DataLakeBuckets"
    actions = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:ListBucket", "s3:GetBucketLocation"]
    resources = flatten([
      for k in ["bronze", "silver", "gold", "script"] : [local.bucket_arns[k], "${local.bucket_arns[k]}/*"]
    ])
  }
  statement {
    sid       = "Kms"
    actions   = local.kms_use_actions
    resources = [aws_kms_key.pipeline.arn]
  }
}

resource "aws_iam_role_policy" "glue" {
  name   = "inline"
  role   = aws_iam_role.glue.id
  policy = data.aws_iam_policy_document.glue.json
}

############################################
# Step Functions
############################################
resource "aws_iam_role" "sfn" {
  name               = "${local.name}-sfn-role"
  assume_role_policy = data.aws_iam_policy_document.assume["states"].json
}

data "aws_iam_policy_document" "sfn" {
  statement {
    sid       = "InvokeLambdas"
    actions   = ["lambda:InvokeFunction"]
    resources = [for f in aws_lambda_function.this : f.arn]
  }
  statement {
    sid       = "RunGlueJobs"
    actions   = ["glue:StartJobRun", "glue:GetJobRun", "glue:GetJobRuns", "glue:BatchStopJobRun"]
    resources = [for j in aws_glue_job.this : j.arn]
  }
  statement {
    sid       = "Alerts"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.alerts.arn]
  }
  statement {
    sid       = "Kms"
    actions   = ["kms:GenerateDataKey*", "kms:Decrypt"]
    resources = [aws_kms_key.pipeline.arn]
  }
  # Required by Step Functions to deliver execution logs (these APIs don't support resource scoping).
  statement {
    sid = "LogDelivery"
    actions = [
      "logs:CreateLogDelivery", "logs:GetLogDelivery", "logs:UpdateLogDelivery", "logs:DeleteLogDelivery",
      "logs:ListLogDeliveries", "logs:PutResourcePolicy", "logs:DescribeResourcePolicies", "logs:DescribeLogGroups",
    ]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "sfn" {
  name   = "inline"
  role   = aws_iam_role.sfn.id
  policy = data.aws_iam_policy_document.sfn.json
}

############################################
# EventBridge -> Step Functions
############################################
resource "aws_iam_role" "events" {
  name               = "${local.name}-events-role"
  assume_role_policy = data.aws_iam_policy_document.assume["events"].json
}

data "aws_iam_policy_document" "events" {
  statement {
    actions   = ["states:StartExecution"]
    resources = [aws_sfn_state_machine.pipeline.arn]
  }
}

resource "aws_iam_role_policy" "events" {
  name   = "inline"
  role   = aws_iam_role.events.id
  policy = data.aws_iam_policy_document.events.json
}
