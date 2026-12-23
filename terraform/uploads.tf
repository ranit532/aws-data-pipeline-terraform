############################################
# Event-driven uploads
#   A CSV dropped in s3://<bronze>/landing/<table>/ (from the dashboard, the
#   console or the CLI) emits an S3 "Object Created" event to EventBridge, which
#   starts the pipeline. The state machine routes it through the upload intake
#   Lambda (validate, promote into actuarial/raw/) and then runs the normal
#   Bronze -> Silver -> DQ -> Gold flow, so every layer is back in sync.
############################################
resource "aws_s3_bucket_notification" "bronze_eventbridge" {
  bucket      = aws_s3_bucket.this["bronze"].id
  eventbridge = true
}

resource "aws_cloudwatch_event_rule" "upload" {
  name        = "${local.name}-upload-landed"
  description = "Starts ${aws_sfn_state_machine.pipeline.name} when a file lands in the Bronze landing zone"
  state       = var.pipeline_paused ? "DISABLED" : "ENABLED" # paused: uploads wait in landing/
  event_pattern = jsonencode({
    source        = ["aws.s3"]
    "detail-type" = ["Object Created"]
    detail = {
      bucket = { name = [aws_s3_bucket.this["bronze"].id] }
      object = { key = [{ prefix = local.prefixes.landing }] }
    }
  })
}

resource "aws_cloudwatch_event_target" "upload" {
  rule     = aws_cloudwatch_event_rule.upload.name
  arn      = aws_sfn_state_machine.pipeline.arn
  role_arn = aws_iam_role.events.arn
}

############################################
# Lambda: upload intake (validate + promote)
############################################
resource "aws_iam_role" "upload_intake" {
  name               = "${local.lambda_names.upload_intake}-role"
  assume_role_policy = data.aws_iam_policy_document.assume["lambda"].json
}

data "aws_iam_policy_document" "upload_intake" {
  statement {
    sid       = "ReadAndClearLanding"
    actions   = ["s3:GetObject", "s3:DeleteObject"]
    resources = ["${local.bucket_arns.bronze}/${local.prefixes.landing}*"]
  }
  statement {
    sid     = "WritePromotedOrRejected"
    actions = ["s3:PutObject"]
    resources = [
      "${local.bucket_arns.bronze}/${local.prefixes.raw}*/entity=UPLOADS/*",
      "${local.bucket_arns.bronze}/${local.prefixes.rejected}*",
    ]
  }
  statement {
    sid       = "ListBronze"
    actions   = ["s3:ListBucket"]
    resources = [local.bucket_arns.bronze]
  }
  statement {
    sid       = "Kms"
    actions   = local.kms_use_actions
    resources = [aws_kms_key.pipeline.arn]
  }
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.lambda["upload_intake"].arn}:*"]
  }
}

resource "aws_iam_role_policy" "upload_intake" {
  name   = "inline"
  role   = aws_iam_role.upload_intake.id
  policy = data.aws_iam_policy_document.upload_intake.json
}
