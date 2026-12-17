############################################
# Optional: dashboard on EKS Auto Mode (enable_dashboard = true)
#
#   VPC (2 AZs, private nodes, one NAT gateway)
#   EKS Auto Mode cluster: AWS runs the nodes, load balancers and Pod Identity
#   ECR repository for the dashboard image (scanned on push, KMS encrypted)
#   Pod Identity role: read-only Athena / Glue / S3 over Silver and Gold, plus
#   the Anthropic API key secret for the data agent
#
# The Kubernetes objects live in dashboard/k8s and are applied by
# scripts/deploy_dashboard.sh, which keeps Terraform free of a kubernetes provider.
############################################
locals {
  dashboard = {
    cluster_name    = "${local.name}-dashboard"
    namespace       = "actuarial"
    service_account = "dashboard"
  }
}

data "aws_availability_zones" "available" {
  state = "available"
}

module "vpc" {
  source  = "terraform-aws-modules/vpc/aws"
  version = "~> 5.21"
  count   = var.enable_dashboard ? 1 : 0

  name = "${local.name}-dashboard"
  cidr = var.vpc_cidr
  azs  = slice(data.aws_availability_zones.available.names, 0, 2)

  private_subnets = [cidrsubnet(var.vpc_cidr, 4, 0), cidrsubnet(var.vpc_cidr, 4, 1)]
  public_subnets  = [cidrsubnet(var.vpc_cidr, 8, 48), cidrsubnet(var.vpc_cidr, 8, 49)]

  enable_nat_gateway   = true
  single_nat_gateway   = true
  enable_dns_hostnames = true

  public_subnet_tags  = { "kubernetes.io/role/elb" = 1 }
  private_subnet_tags = { "kubernetes.io/role/internal-elb" = 1 }
}

module "eks" {
  source  = "terraform-aws-modules/eks/aws"
  version = "~> 20.33"
  count   = var.enable_dashboard ? 1 : 0

  cluster_name    = local.dashboard.cluster_name
  cluster_version = var.eks_kubernetes_version

  # API endpoint reachable only from the allow-listed CIDRs.
  cluster_endpoint_public_access       = true
  cluster_endpoint_public_access_cidrs = var.dashboard_allowed_cidrs

  # Whoever runs terraform apply gets cluster-admin (needed by deploy_dashboard.sh).
  enable_cluster_creator_admin_permissions = true

  # Auto Mode: AWS manages compute, load balancing, storage and Pod Identity.
  cluster_compute_config = {
    enabled    = true
    node_pools = ["general-purpose"]
  }

  vpc_id     = module.vpc[0].vpc_id
  subnet_ids = module.vpc[0].private_subnets

  # Kubernetes secrets encrypted with the pipeline CMK.
  create_kms_key = false
  cluster_encryption_config = {
    resources        = ["secrets"]
    provider_key_arn = aws_kms_key.pipeline.arn
  }

  cloudwatch_log_group_retention_in_days = var.log_retention_days
}

resource "aws_ecr_repository" "dashboard" {
  count                = var.enable_dashboard ? 1 : 0
  name                 = "${local.name}/dashboard"
  image_tag_mutability = "IMMUTABLE"
  force_delete         = var.force_destroy_buckets

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "KMS"
    kms_key         = aws_kms_key.pipeline.arn
  }
}

resource "aws_ecr_lifecycle_policy" "dashboard" {
  count      = var.enable_dashboard ? 1 : 0
  repository = aws_ecr_repository.dashboard[0].name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the 10 most recent images"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 10 }
      action       = { type = "expire" }
    }]
  })
}

############################################
# Pod Identity: what the dashboard pod may do
############################################
data "aws_iam_policy_document" "dashboard_assume" {
  statement {
    actions = ["sts:AssumeRole", "sts:TagSession"]
    principals {
      type        = "Service"
      identifiers = ["pods.eks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "dashboard" {
  count              = var.enable_dashboard ? 1 : 0
  name               = "${local.name}-dashboard-pod"
  assume_role_policy = data.aws_iam_policy_document.dashboard_assume.json
}

data "aws_iam_policy_document" "dashboard" {
  statement {
    sid = "Athena"
    actions = [
      "athena:StartQueryExecution", "athena:GetQueryExecution", "athena:GetQueryResults",
      "athena:StopQueryExecution", "athena:GetWorkGroup",
    ]
    resources = [aws_athena_workgroup.pipeline.arn]
  }
  statement {
    sid     = "GlueCatalogRead"
    actions = ["glue:GetDatabase", "glue:GetDatabases", "glue:GetTable", "glue:GetTables", "glue:GetPartition", "glue:GetPartitions", "glue:BatchGetPartition"]
    resources = [
      local.glue_catalog_arn,
      local.glue_db_arns.silver, local.glue_table_arns.silver,
      local.glue_db_arns.gold, local.glue_table_arns.gold,
    ]
  }
  statement {
    sid     = "ReadSilverGold"
    actions = ["s3:GetObject", "s3:ListBucket", "s3:GetBucketLocation"]
    resources = [
      local.bucket_arns.silver, "${local.bucket_arns.silver}/*",
      local.bucket_arns.gold, "${local.bucket_arns.gold}/*",
    ]
  }
  statement {
    sid       = "AthenaResults"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:ListBucket", "s3:GetBucketLocation", "s3:AbortMultipartUpload"]
    resources = [local.bucket_arns.athena, "${local.bucket_arns.athena}/*"]
  }
  statement {
    sid       = "AnthropicKey"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.anthropic_api_key.arn]
  }
  statement {
    sid       = "Kms"
    actions   = local.kms_use_actions
    resources = [aws_kms_key.pipeline.arn]
  }
}

resource "aws_iam_role_policy" "dashboard" {
  count  = var.enable_dashboard ? 1 : 0
  name   = "inline"
  role   = aws_iam_role.dashboard[0].id
  policy = data.aws_iam_policy_document.dashboard.json
}

resource "aws_eks_pod_identity_association" "dashboard" {
  count           = var.enable_dashboard ? 1 : 0
  cluster_name    = module.eks[0].cluster_name
  namespace       = local.dashboard.namespace
  service_account = local.dashboard.service_account
  role_arn        = aws_iam_role.dashboard[0].arn
}
