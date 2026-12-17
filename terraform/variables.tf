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
  default     = "actuarial-platform"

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
variable "feed_scale" {
  description = "Volume of each hourly policy admin feed batch (1.0 = roughly the policy count of the backfill, spread over a year)."
  type        = number
  default     = 1.0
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

variable "dq_freshness_hours" {
  description = "Data quality: a Silver table fails if it was last processed longer ago than this."
  type        = number
  default     = 48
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
  description = "Glue workers for the Bronze -> Silver job (minimum 2). 4 x G.1X handles the ~12M-row premium ledger in a few minutes."
  type        = number
  default     = 4
}

variable "glue_timeout_minutes" {
  description = "Hard timeout for the Glue job run (cost guard rail)."
  type        = number
  default     = 60
}

variable "codebuild_compute_type" {
  description = "CodeBuild compute type for the dbt build (dbt only sends SQL to Athena, so small is enough)."
  type        = string
  default     = "BUILD_GENERAL1_SMALL"
}

############################################
# Optional: QuickSight
############################################
variable "enable_quicksight" {
  description = <<-EOT
    Create the QuickSight Athena data source and datasets over the Gold marts.
    Needs a QuickSight subscription in the account first (console, one-time) and
    quicksight_principal_arn. Off by default because QuickSight is billed per user.
  EOT
  type        = bool
  default     = false
}

variable "quicksight_principal_arn" {
  description = "ARN of the QuickSight user or group that owns the data source and datasets, e.g. arn:aws:quicksight:<region>:<account>:user/default/<name>."
  type        = string
  default     = null
}

############################################
# Optional: dashboard on EKS
############################################
variable "enable_dashboard" {
  description = <<-EOT
    Create the EKS Auto Mode cluster, VPC, ECR repository and IAM for the React
    dashboard. Off by default: an EKS cluster and NAT gateway cost roughly
    USD 0.20/hour even when idle. Deploy the app afterwards with `make dashboard-deploy`.
  EOT
  type        = bool
  default     = false
}

variable "eks_kubernetes_version" {
  description = "Kubernetes version for the dashboard cluster."
  type        = string
  default     = "1.33"
}

variable "dashboard_allowed_cidrs" {
  description = "CIDR ranges allowed to reach the dashboard load balancer and the EKS API endpoint. Set to your own IP (x.x.x.x/32)."
  type        = list(string)
  default     = []

  validation {
    condition     = alltrue([for c in var.dashboard_allowed_cidrs : can(cidrhost(c, 0)) && c != "0.0.0.0/0"])
    error_message = "dashboard_allowed_cidrs must be valid CIDRs and must not be 0.0.0.0/0."
  }

  validation {
    condition     = !var.enable_dashboard || length(var.dashboard_allowed_cidrs) > 0
    error_message = "Set dashboard_allowed_cidrs (e.g. your IP as x.x.x.x/32) when enable_dashboard = true."
  }
}

variable "vpc_cidr" {
  description = "CIDR of the dashboard VPC."
  type        = string
  default     = "10.40.0.0/16"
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
