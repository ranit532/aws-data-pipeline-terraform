output "buckets" {
  description = "Data lake bucket names."
  value       = { for k, b in aws_s3_bucket.this : k => b.id }
}

output "glue_databases" {
  description = "Glue catalog databases per layer."
  value       = { for k, d in aws_glue_catalog_database.this : k => d.name }
}

output "glue_jobs" {
  value = { for k, j in aws_glue_job.this : k => j.name }
}

output "bronze_crawler" {
  value = aws_glue_crawler.bronze_raw.name
}

output "lambda_functions" {
  value = { for k, f in aws_lambda_function.this : k => f.function_name }
}

output "dbt_codebuild_project" {
  value = aws_codebuild_project.dbt.name
}

output "seed_codebuild_project" {
  description = "Generates the synthetic backfill in AWS (make seed)."
  value       = aws_codebuild_project.seed.name
}

output "state_machine_arn" {
  value = aws_sfn_state_machine.pipeline.arn
}

output "athena_workgroup" {
  value = aws_athena_workgroup.pipeline.name
}

output "athena_results_location" {
  value = "s3://${aws_s3_bucket.this["athena"].id}/"
}

output "sns_topic_arn" {
  value = aws_sns_topic.alerts.arn
}

output "anthropic_api_secret_id" {
  description = "Secret to populate with scripts/set_anthropic_api_key.sh (the value is never stored in Terraform)."
  value       = aws_secretsmanager_secret.anthropic_api_key.name
}

output "dbt_env" {
  description = "Environment variables for running dbt locally (make dbt-env)."
  value = {
    DBT_GOLD_DATABASE    = aws_glue_catalog_database.this["gold"].name
    DBT_SILVER_DATABASE  = aws_glue_catalog_database.this["silver"].name
    DBT_ATHENA_WORKGROUP = aws_athena_workgroup.dbt.name
    DBT_S3_STAGING_DIR   = "s3://${aws_s3_bucket.this["athena"].id}/dbt/"
    DBT_S3_DATA_DIR      = "s3://${aws_s3_bucket.this["gold"].id}/${local.prefixes.dbt_gold}"
  }
}

output "dashboard" {
  description = "Dashboard deployment details (null when enable_dashboard = false)."
  value = var.enable_dashboard ? {
    cluster_name    = local.dashboard.cluster_name
    running         = local.dashboard_on
    ecr_repository  = aws_ecr_repository.dashboard[0].repository_url
    namespace       = local.dashboard.namespace
    service_account = local.dashboard.service_account
    allowed_cidrs   = var.dashboard_allowed_cidrs
    deploy_project  = local.dashboard_on ? aws_codebuild_project.dashboard_deploy[0].name : null
    url_parameter   = aws_ssm_parameter.dashboard_url[0].name
  } : null
}

output "quicksight_datasets" {
  description = "QuickSight dataset IDs (empty when enable_quicksight = false)."
  value       = [for d in aws_quicksight_data_set.gold : d.data_set_id]
}
