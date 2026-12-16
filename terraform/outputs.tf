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
  value = aws_glue_crawler.bronze_raw_statistics.name
}

output "lambda_functions" {
  value = { for k, f in aws_lambda_function.this : k => f.function_name }
}

output "state_machine_arn" {
  value = aws_sfn_state_machine.pipeline.arn
}

output "athena_workgroup" {
  value = aws_athena_workgroup.pipeline.name
}

output "sns_topic_arn" {
  value = aws_sns_topic.alerts.arn
}

output "youtube_api_secret_id" {
  description = "Secret to populate with scripts/set_youtube_api_key.sh (value is never stored in Terraform)."
  value       = aws_secretsmanager_secret.youtube_api_key.name
}
