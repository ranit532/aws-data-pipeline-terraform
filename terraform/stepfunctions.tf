resource "aws_cloudwatch_log_group" "sfn" {
  name              = "/aws/vendedlogs/states/${local.name}-pipeline"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.pipeline.arn
}

resource "aws_sfn_state_machine" "pipeline" {
  name     = "${local.name}-pipeline"
  role_arn = aws_iam_role.sfn.arn

  definition = templatefile("${path.module}/templates/pipeline.asl.json.tftpl", {
    policy_admin_feed_lambda_arn = aws_lambda_function.this["policy_admin_feed"].arn
    json_to_parquet_lambda_arn   = aws_lambda_function.this["json_to_parquet"].arn
    data_quality_lambda_arn      = aws_lambda_function.this["data_quality"].arn
    upload_intake_lambda_arn     = aws_lambda_function.this["upload_intake"].arn
    bronze_to_silver_job         = aws_glue_job.this["bronze_to_silver"].name
    bronze_crawler               = aws_glue_crawler.bronze_raw.name
    dbt_codebuild_project        = aws_codebuild_project.dbt.name
    silver_database              = aws_glue_catalog_database.this["silver"].name
    sns_topic_arn                = aws_sns_topic.alerts.arn
  })

  logging_configuration {
    # include_execution_data=false keeps payloads (data samples) out of logs.
    log_destination        = "${aws_cloudwatch_log_group.sfn.arn}:*"
    include_execution_data = false
    level                  = "ERROR"
  }

  depends_on = [aws_iam_role_policy.sfn]
}

############################################
# Optional schedule (disabled by default)
############################################
resource "aws_cloudwatch_event_rule" "schedule" {
  name                = "${local.name}-schedule"
  description         = "Runs ${aws_sfn_state_machine.pipeline.name} on a schedule"
  schedule_expression = var.schedule_expression
  state               = var.enable_schedule && !var.pipeline_paused ? "ENABLED" : "DISABLED"
}

resource "aws_cloudwatch_event_target" "schedule" {
  rule     = aws_cloudwatch_event_rule.schedule.name
  arn      = aws_sfn_state_machine.pipeline.arn
  role_arn = aws_iam_role.events.arn
  input    = jsonencode({ triggered_by = "eventbridge_schedule" })
}
