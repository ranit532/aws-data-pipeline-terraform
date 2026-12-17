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
    lambda    = "lambda.amazonaws.com"
    glue      = "glue.amazonaws.com"
    states    = "states.amazonaws.com"
    events    = "events.amazonaws.com"
    codebuild = "codebuild.amazonaws.com"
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
# Lambda: policy admin feed (writes hourly batches to Bronze)
############################################
resource "aws_iam_role" "policy_admin_feed" {
  name               = "${local.lambda_names.policy_admin_feed}-role"
  assume_role_policy = data.aws_iam_policy_document.assume["lambda"].json
}

data "aws_iam_policy_document" "policy_admin_feed" {
  statement {
    sid       = "ReadReference"
    actions   = ["s3:GetObject"]
    resources = ["${local.bucket_arns.bronze}/${local.prefixes.reference}*"]
  }
  statement {
    sid     = "WriteFeedAndMarketData"
    actions = ["s3:PutObject"]
    resources = [
      "${local.bucket_arns.bronze}/${local.prefixes.feed}*",
      "${local.bucket_arns.bronze}/${local.prefixes.market}*",
    ]
  }
  statement {
    sid       = "ListBronze"
    actions   = ["s3:ListBucket"]
    resources = [local.bucket_arns.bronze]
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
    resources = ["${aws_cloudwatch_log_group.lambda["policy_admin_feed"].arn}:*"]
  }
}

resource "aws_iam_role_policy" "policy_admin_feed" {
  name   = "inline"
  role   = aws_iam_role.policy_admin_feed.id
  policy = data.aws_iam_policy_document.policy_admin_feed.json
}

############################################
# Lambda: valuation / market / reference JSON -> Silver Parquet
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
    sid     = "ReadBronzeJson"
    actions = ["s3:GetObject"]
    resources = [
      "${local.bucket_arns.bronze}/${local.prefixes.valuation}*",
      "${local.bucket_arns.bronze}/${local.prefixes.market}*",
      "${local.bucket_arns.bronze}/${local.prefixes.reference}*",
    ]
  }
  statement {
    sid       = "WriteSilver"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${local.bucket_arns.silver}/${local.prefixes.silver}*"]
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
    sid       = "StartBronzeCrawler"
    actions   = ["glue:StartCrawler", "glue:GetCrawler"]
    resources = ["arn:${local.partition}:glue:${local.region}:${local.account_id}:crawler/${aws_glue_crawler.bronze_raw.name}"]
  }
  statement {
    sid       = "RunDbtBuild"
    actions   = ["codebuild:StartBuild", "codebuild:StopBuild", "codebuild:BatchGetBuilds"]
    resources = [aws_codebuild_project.dbt.arn]
  }
  # startBuild.sync waits through a Step Functions-managed EventBridge rule.
  statement {
    sid       = "SyncIntegrationRule"
    actions   = ["events:PutTargets", "events:PutRule", "events:DescribeRule"]
    resources = ["arn:${local.partition}:events:${local.region}:${local.account_id}:rule/StepFunctionsGetEventForCodeBuildStartBuildRule"]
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

############################################
# CodeBuild: dbt builds the Gold layer on Athena
############################################
resource "aws_iam_role" "codebuild_dbt" {
  name               = "${local.dbt_project_name}-role"
  assume_role_policy = data.aws_iam_policy_document.assume["codebuild"].json
}

data "aws_iam_policy_document" "codebuild_dbt" {
  statement {
    sid       = "ReadDbtProject"
    actions   = ["s3:GetObject", "s3:GetObjectVersion"]
    resources = ["${local.bucket_arns.script}/${local.prefixes.dbt_code}*"]
  }
  statement {
    sid       = "ReadSilver"
    actions   = ["s3:GetObject", "s3:ListBucket", "s3:GetBucketLocation"]
    resources = [local.bucket_arns.silver, "${local.bucket_arns.silver}/*"]
  }
  statement {
    sid       = "WriteGold"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:ListBucket", "s3:GetBucketLocation", "s3:AbortMultipartUpload"]
    resources = [local.bucket_arns.gold, "${local.bucket_arns.gold}/*"]
  }
  statement {
    sid       = "AthenaResults"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:ListBucket", "s3:GetBucketLocation", "s3:AbortMultipartUpload"]
    resources = [local.bucket_arns.athena, "${local.bucket_arns.athena}/*"]
  }
  statement {
    # Builds before the dbt workgroup existed left Gold table data under
    # results/tables/; dbt deletes it when it replaces those tables.
    sid       = "AthenaCleanupLegacyTables"
    actions   = ["s3:DeleteObject"]
    resources = ["${local.bucket_arns.athena}/results/tables/*"]
  }
  statement {
    sid = "Athena"
    actions = [
      "athena:StartQueryExecution", "athena:GetQueryExecution", "athena:GetQueryResults",
      "athena:StopQueryExecution", "athena:GetWorkGroup", "athena:ListDataCatalogs",
      "athena:GetDataCatalog", "athena:ListDatabases", "athena:GetDatabase", "athena:ListTableMetadata", "athena:GetTableMetadata",
    ]
    resources = [aws_athena_workgroup.dbt.arn, "arn:${local.partition}:athena:${local.region}:${local.account_id}:datacatalog/*"]
  }
  statement {
    sid = "GlueCatalogReadSilver"
    actions = [
      "glue:GetDatabase", "glue:GetDatabases", "glue:GetTable", "glue:GetTables",
      "glue:GetPartition", "glue:GetPartitions", "glue:BatchGetPartition",
    ]
    resources = [local.glue_catalog_arn, local.glue_db_arns.silver, local.glue_table_arns.silver]
  }
  statement {
    sid = "GlueCatalogWriteGold"
    actions = [
      "glue:GetDatabase", "glue:GetDatabases", "glue:GetTable", "glue:GetTables", "glue:CreateTable", "glue:UpdateTable",
      "glue:DeleteTable", "glue:BatchDeleteTable", "glue:GetTableVersions", "glue:DeleteTableVersion",
      "glue:BatchDeleteTableVersion", "glue:GetPartition", "glue:GetPartitions", "glue:BatchGetPartition",
      "glue:CreatePartition", "glue:BatchCreatePartition", "glue:DeletePartition", "glue:BatchDeletePartition",
    ]
    resources = [local.glue_catalog_arn, local.glue_db_arns.gold, local.glue_table_arns.gold]
  }
  statement {
    sid       = "Kms"
    actions   = local.kms_use_actions
    resources = [aws_kms_key.pipeline.arn]
  }
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.codebuild_dbt.arn}:*"]
  }
}

resource "aws_iam_role_policy" "codebuild_dbt" {
  name   = "inline"
  role   = aws_iam_role.codebuild_dbt.id
  policy = data.aws_iam_policy_document.codebuild_dbt.json
}

# X-Ray tracing for the Lambdas (tracing_config = Active)
resource "aws_iam_role_policy_attachment" "lambda_xray" {
  for_each = {
    policy_admin_feed = aws_iam_role.policy_admin_feed.name
    json_to_parquet   = aws_iam_role.json_to_parquet.name
    data_quality      = aws_iam_role.data_quality.name
    upload_intake     = aws_iam_role.upload_intake.name
  }
  role       = each.value
  policy_arn = "arn:${data.aws_partition.current.partition}:iam::aws:policy/AWSXRayDaemonWriteAccess"
}
