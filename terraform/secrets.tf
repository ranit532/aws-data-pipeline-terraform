# The YouTube Data API key lives in Secrets Manager.
#
# SECURITY: Terraform creates only the empty secret *container*. The value is
# written out-of-band by scripts/set_youtube_api_key.sh, so the key never appears
# in .tf files, tfvars, plan output or Terraform state. The ingestion Lambda reads
# it at runtime; if no key has been set, live ingestion is skipped and the pipeline
# still processes the Kaggle backfill.
resource "aws_secretsmanager_secret" "youtube_api_key" {
  name                    = "${local.name}/youtube-api-key"
  description             = "YouTube Data API v3 key used by ${local.lambda_names.ingestion}"
  kms_key_id              = aws_kms_key.pipeline.arn
  recovery_window_in_days = var.environment == "prod" ? 30 : 0
}
