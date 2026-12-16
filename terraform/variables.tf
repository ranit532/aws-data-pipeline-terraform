############################################
# Account / environment
############################################
variable "aws_region" {
  description = "AWS region to deploy into."
  type        = string
  default     = "ap-south-1"
}

variable "aws_profile" {
  description = "Optional named AWS CLI profile. Leave null to use env vars / default credential chain."
  type        = string
  default     = null
}

variable "allowed_account_ids" {
  description = "If set, Terraform refuses to run against any other AWS account (prevents deploying to the wrong account)."
  type        = list(string)
  default     = []
}

variable "project_name" {
  description = "Prefix for every resource name."
  type        = string
  default     = "yt-data-pipeline"

  validation {
    condition     = can(regex("^[a-z0-9-]{3,24}$", var.project_name))
    error_message = "project_name must be 3-24 chars of lowercase letters, digits and hyphens."
  }
}

variable "environment" {
  description = "Deployment environment (dev, staging, prod)."
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of dev, staging, prod."
  }
}

variable "extra_tags" {
  description = "Additional tags applied to every resource."
  type        = map(string)
  default     = {}
}

############################################
# Data / pipeline behaviour
############################################
variable "youtube_regions" {
  description = "Region codes the ingestion Lambda pulls from the YouTube Data API."
  type        = list(string)
  default     = ["US", "GB", "CA", "DE", "FR", "IN", "JP", "KR", "MX", "RU"]
}

variable "processing_regions" {
  description = "Region partitions (lower case) the Bronze->Silver Glue job processes. The Kaggle backfill for these regions is UTF-8 clean."
  type        = list(string)
  default     = ["ca", "gb", "us", "in"]
}

variable "alert_email" {
  description = "Optional e-mail address subscribed to pipeline alerts. Set it in terraform.tfvars (git-ignored), never in committed files."
  type        = string
  default     = null
  sensitive   = true
}

variable "enable_schedule" {
  description = "Run the pipeline automatically on schedule_expression. Off by default to avoid surprise costs."
  type        = bool
  default     = false
}

variable "schedule_expression" {
  description = "EventBridge schedule for the pipeline."
  type        = string
  default     = "rate(6 hours)"
}

variable "dq_min_row_count" {
  description = "Data quality: minimum rows a Silver table must contain."
  type        = number
  default     = 10
}

variable "dq_max_null_percent" {
  description = "Data quality: maximum allowed null percentage in critical columns."
  type        = number
  default     = 5
}

############################################
# Compute sizing
############################################
variable "lambda_runtime" {
  description = "Python runtime for all Lambdas. Must match the AWS SDK for pandas layer."
  type        = string
  default     = "python3.12"
}

variable "aws_sdk_pandas_layer_arn" {
  description = <<-EOT
    Full ARN of the AWS-managed "AWS SDK for pandas" (awswrangler) Lambda layer for your region and runtime.
    Leave null to build it from aws_sdk_pandas_layer_version.
    Look up current ARNs at https://aws-sdk-pandas.readthedocs.io/en/stable/layers.html
  EOT
  type        = string
  default     = null
}

variable "aws_sdk_pandas_layer_version" {
  description = "Version number of the AWSSDKPandas-Python312 layer (used only when aws_sdk_pandas_layer_arn is null)."
  type        = number
  default     = 16
}

variable "glue_version" {
  description = "AWS Glue version for the Spark jobs."
  type        = string
  default     = "4.0"
}

variable "glue_worker_type" {
  description = "Glue worker type."
  type        = string
  default     = "G.1X"
}

variable "glue_number_of_workers" {
  description = "Glue workers per job (minimum 2)."
  type        = number
  default     = 2
}

variable "glue_timeout_minutes" {
  description = "Hard timeout for each Glue job run (cost guard rail)."
  type        = number
  default     = 30
}

############################################
# Operations / retention
############################################
variable "log_retention_days" {
  description = "CloudWatch log retention for Lambdas and Step Functions."
  type        = number
  default     = 30
}

variable "athena_bytes_scanned_cutoff" {
  description = "Per-query Athena scan limit in bytes (cost guard rail). Default 10 GB."
  type        = number
  default     = 10737418240
}

variable "force_destroy_buckets" {
  description = "Allow `terraform destroy` to delete non-empty buckets. Convenient for dev; set false for prod."
  type        = bool
  default     = true
}
