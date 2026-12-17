# The Anthropic API key used by the data agent ("Ask the data" in the dashboard)
# lives in Secrets Manager.
#
# SECURITY: Terraform creates only the empty secret *container*. The value is
# written out-of-band by scripts/set_anthropic_api_key.sh, so the key never
# appears in .tf files, tfvars, plan output or Terraform state. The dashboard
# reads it at runtime through EKS Pod Identity; without a key, the dashboard
# works and only the "Ask the data" tab is disabled.
resource "aws_secretsmanager_secret" "anthropic_api_key" {
  name                    = "${local.name}/anthropic-api-key"
  description             = "Anthropic API key for the ${local.name} data agent"
  kms_key_id              = aws_kms_key.pipeline.arn
  recovery_window_in_days = var.environment == "prod" ? 30 : 0
}
