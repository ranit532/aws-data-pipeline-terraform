resource "aws_sns_topic" "alerts" {
  name              = "${local.name}-alerts"
  kms_master_key_id = aws_kms_key.pipeline.arn
}

# E-mail subscription is optional and the address comes from git-ignored tfvars.
# AWS sends a confirmation e-mail that must be accepted before alerts arrive.
resource "aws_sns_topic_subscription" "email" {
  count     = var.alert_email == null ? 0 : 1
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}
