# SECURITY: no credentials are ever written here.
# The AWS provider resolves credentials from the standard chain, in order:
#   1. AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY / AWS_SESSION_TOKEN env vars
#   2. AWS_PROFILE (or var.aws_profile) from ~/.aws/credentials or AWS SSO
#   3. Instance / container role (CI runners using OIDC, etc.)
provider "aws" {
  region  = var.aws_region
  profile = var.aws_profile

  # Optional guard rail: refuse to run against any account not in this list.
  allowed_account_ids = length(var.allowed_account_ids) > 0 ? var.allowed_account_ids : null

  default_tags {
    tags = merge(
      {
        Project     = var.project_name
        Environment = var.environment
        ManagedBy   = "terraform"
      },
      var.extra_tags,
    )
  }
}
