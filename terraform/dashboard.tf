############################################
# Optional: dashboard on EKS Auto Mode (enable_dashboard = true)
#
#   VPC (2 AZs, private nodes, one NAT gateway)
#   EKS Auto Mode cluster: AWS runs the nodes, load balancers and Pod Identity
#   ECR repository for the dashboard image (scanned on push, KMS encrypted)
#   Pod Identity role: read-only Athena / Glue / S3 over Silver and Gold, plus
#   the Anthropic API key secret for the data agent
#
#   CodeBuild project (in the VPC) that builds the image, pushes it to ECR and
#   applies the Kubernetes manifests in dashboard/k8s. No local Docker or kubectl.
#   Run it with `make dashboard-deploy`.
############################################
locals {
  # dashboard_running is the day/night switch (scripts/platform.sh). Off removes
  # only what costs money while idle: the VPC and its NAT gateway, the EKS
  # cluster and its nodes, and the deploy build that runs inside the VPC. The
  # image repository, IAM roles, source bundle and URL parameter stay.
  dashboard_on = var.enable_dashboard && var.dashboard_running

  dashboard = {
    cluster_name    = "${local.name}-eks"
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
  count   = local.dashboard_on ? 1 : 0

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
  count   = local.dashboard_on ? 1 : 0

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

  # The deploy build reaches the API through the private endpoint, from inside the VPC.
  cluster_endpoint_private_access = true
  cluster_security_group_additional_rules = {
    dashboard_build = {
      description              = "CodeBuild dashboard deploy to the Kubernetes API"
      type                     = "ingress"
      protocol                 = "tcp"
      from_port                = 443
      to_port                  = 443
      source_security_group_id = aws_security_group.dashboard_build[0].id
    }
  }

  # The deploy role applies namespace-level and cluster-level objects (the
  # Namespace itself), so it gets cluster admin. Only the build can assume it.
  access_entries = {
    dashboard_build = {
      principal_arn = aws_iam_role.dashboard_build[0].arn
      policy_associations = {
        admin = {
          policy_arn   = "arn:${local.partition}:eks::aws:cluster-access-policy/AmazonEKSClusterAdminPolicy"
          access_scope = { type = "cluster" }
        }
      }
    }
  }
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
    sid       = "UploadToLanding"
    actions   = ["s3:PutObject"]
    resources = ["${local.bucket_arns.bronze}/${local.prefixes.landing}*"]
  }
  statement {
    sid     = "ReadUploadStatus"
    actions = ["s3:GetObject"]
    resources = [
      "${local.bucket_arns.bronze}/${local.prefixes.raw}*/entity=UPLOADS/*",
      "${local.bucket_arns.bronze}/${local.prefixes.rejected}*",
    ]
  }
  statement {
    sid       = "ListBronze"
    actions   = ["s3:ListBucket"]
    resources = [local.bucket_arns.bronze]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["${local.prefixes.landing}*", "${local.prefixes.raw}*", "${local.prefixes.rejected}*"]
    }
  }
  statement {
    sid       = "PipelineRuns"
    actions   = ["states:ListExecutions", "states:StartExecution"]
    resources = [aws_sfn_state_machine.pipeline.arn]
  }
  statement {
    sid       = "PipelineRunDetails"
    actions   = ["states:DescribeExecution"]
    resources = ["arn:${local.partition}:states:${local.region}:${local.account_id}:execution:${aws_sfn_state_machine.pipeline.name}:*"]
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
  count           = local.dashboard_on ? 1 : 0
  cluster_name    = module.eks[0].cluster_name
  namespace       = local.dashboard.namespace
  service_account = local.dashboard.service_account
  role_arn        = aws_iam_role.dashboard[0].arn
}

############################################
# Build + deploy in AWS: CodeBuild (privileged, for the image build) in the VPC
############################################
locals {
  # Everything the image build needs, zipped from the repository by Terraform.
  dashboard_files = concat(
    [for f in fileset("${path.module}/../dashboard", "**") : "dashboard/${f}"
      # Skip build output and anything hidden (.venv, .env, .DS_Store): local-only, and may hold secrets.
    if !startswith(f, "frontend/node_modules/") && !startswith(f, "frontend/dist/") && !startswith(f, "k8s/overlays/") && !strcontains(f, "__pycache__") && !startswith(f, ".") && !strcontains(f, "/.")],
    ["agent/data_agent.py", "dbt/models/marts/schema.yml", "dbt/models/marts/semantic_models.yml", "src/lambdas/upload_intake/lambda_function.py"],
  )
}

data "archive_file" "dashboard_source" {
  count       = var.enable_dashboard ? 1 : 0
  type        = "zip"
  output_path = "${path.module}/build/dashboard_source.zip"

  dynamic "source" {
    for_each = toset(local.dashboard_files)
    content {
      content  = file("${path.module}/../${source.value}")
      filename = source.value
    }
  }
}

resource "aws_s3_object" "dashboard_source" {
  count       = var.enable_dashboard ? 1 : 0
  bucket      = aws_s3_bucket.this["script"].id
  key         = "dashboard/dashboard_source.zip"
  source      = data.archive_file.dashboard_source[0].output_path
  source_hash = data.archive_file.dashboard_source[0].output_md5

  depends_on = [aws_s3_bucket_server_side_encryption_configuration.this]
}

resource "aws_security_group" "dashboard_build" {
  count       = local.dashboard_on ? 1 : 0
  name        = "${local.name}-dashboard-build"
  description = "CodeBuild dashboard build: egress only"
  vpc_id      = module.vpc[0].vpc_id

  egress {
    description = "ECR, ECR Public, S3, EKS API, package mirrors"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
  egress {
    description = "Package mirrors over HTTP (dnf)"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
  egress {
    description = "DNS"
    from_port   = 53
    to_port     = 53
    protocol    = "udp"
    cidr_blocks = [var.vpc_cidr]
  }
}

resource "aws_iam_role" "dashboard_build" {
  count              = var.enable_dashboard ? 1 : 0
  name               = "${local.name}-dashboard-build"
  assume_role_policy = data.aws_iam_policy_document.assume["codebuild"].json
}

data "aws_iam_policy_document" "dashboard_build" {
  count = var.enable_dashboard ? 1 : 0

  statement {
    sid       = "ReadSource"
    actions   = ["s3:GetObject", "s3:GetObjectVersion"]
    resources = ["${local.bucket_arns.script}/dashboard/*"]
  }
  statement {
    sid       = "EcrAuth"
    actions   = ["ecr:GetAuthorizationToken", "ecr-public:GetAuthorizationToken", "sts:GetServiceBearerToken"]
    resources = ["*"]
  }
  statement {
    sid = "EcrPush"
    actions = [
      "ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:InitiateLayerUpload",
      "ecr:UploadLayerPart", "ecr:CompleteLayerUpload", "ecr:PutImage", "ecr:DescribeImages",
    ]
    resources = [aws_ecr_repository.dashboard[0].arn]
  }
  statement {
    sid       = "Eks"
    actions   = ["eks:DescribeCluster"]
    resources = ["arn:${local.partition}:eks:${local.region}:${local.account_id}:cluster/${local.dashboard.cluster_name}"]
  }
  statement {
    sid       = "PublishUrl"
    actions   = ["ssm:PutParameter", "ssm:GetParameter"]
    resources = [aws_ssm_parameter.dashboard_url[0].arn]
  }
  # CodeBuild in a VPC manages its own network interfaces.
  statement {
    sid = "VpcNetworking"
    actions = [
      "ec2:CreateNetworkInterface", "ec2:DescribeNetworkInterfaces", "ec2:DeleteNetworkInterface",
      "ec2:DescribeSubnets", "ec2:DescribeSecurityGroups", "ec2:DescribeDhcpOptions", "ec2:DescribeVpcs",
    ]
    resources = ["*"]
  }
  statement {
    sid       = "VpcNetworkInterfacePermission"
    actions   = ["ec2:CreateNetworkInterfacePermission"]
    resources = ["arn:${local.partition}:ec2:${local.region}:${local.account_id}:network-interface/*"]
    condition {
      test     = "StringEquals"
      variable = "ec2:AuthorizedService"
      values   = ["codebuild.amazonaws.com"]
    }
  }
  statement {
    sid       = "Kms"
    actions   = local.kms_use_actions
    resources = [aws_kms_key.pipeline.arn]
  }
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.dashboard_build[0].arn}:*"]
  }
}

resource "aws_iam_role_policy" "dashboard_build" {
  count  = var.enable_dashboard ? 1 : 0
  name   = "inline"
  role   = aws_iam_role.dashboard_build[0].id
  policy = data.aws_iam_policy_document.dashboard_build[0].json
}

resource "aws_cloudwatch_log_group" "dashboard_build" {
  count             = var.enable_dashboard ? 1 : 0
  name              = "/aws/codebuild/${local.name}-dashboard-deploy"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.pipeline.arn
}

# The build writes the dashboard's load balancer URL here.
resource "aws_ssm_parameter" "dashboard_url" {
  count       = var.enable_dashboard ? 1 : 0
  name        = "/${local.name}/dashboard-url"
  description = "Dashboard URL, written by the deploy build"
  type        = "String"
  value       = "pending: run make dashboard-deploy"

  lifecycle {
    ignore_changes = [value]
  }
}

resource "aws_codebuild_project" "dashboard_deploy" {
  count          = local.dashboard_on ? 1 : 0
  name           = "${local.name}-dashboard-deploy"
  description    = "Builds the dashboard image, pushes it to ECR and deploys it to EKS"
  service_role   = aws_iam_role.dashboard_build[0].arn
  build_timeout  = 45
  encryption_key = aws_kms_key.pipeline.arn

  source {
    type      = "S3"
    location  = "${aws_s3_bucket.this["script"].id}/${aws_s3_object.dashboard_source[0].key}"
    buildspec = "dashboard/buildspec.yml"
  }

  artifacts {
    type = "NO_ARTIFACTS"
  }

  environment {
    type            = "LINUX_CONTAINER"
    compute_type    = "BUILD_GENERAL1_MEDIUM"
    image           = "aws/codebuild/amazonlinux2-x86_64-standard:5.0"
    privileged_mode = true # needed to build a container image inside CodeBuild

    dynamic "environment_variable" {
      for_each = {
        ECR_REPOSITORY      = aws_ecr_repository.dashboard[0].repository_url
        EKS_CLUSTER         = module.eks[0].cluster_name
        ATHENA_WORKGROUP    = aws_athena_workgroup.pipeline.name
        GOLD_DATABASE       = aws_glue_catalog_database.this["gold"].name
        SILVER_DATABASE     = aws_glue_catalog_database.this["silver"].name
        ANTHROPIC_SECRET_ID = aws_secretsmanager_secret.anthropic_api_key.name
        ALLOWED_CIDRS_JSON  = jsonencode(var.dashboard_allowed_cidrs)
        URL_PARAMETER       = aws_ssm_parameter.dashboard_url[0].name
        BRONZE_BUCKET       = aws_s3_bucket.this["bronze"].id
        STATE_MACHINE_ARN   = aws_sfn_state_machine.pipeline.arn
        MAX_UPLOAD_MB       = tostring(var.max_upload_mb)
      }
      content {
        name  = environment_variable.key
        value = environment_variable.value
      }
    }
  }

  vpc_config {
    vpc_id             = module.vpc[0].vpc_id
    subnets            = module.vpc[0].private_subnets
    security_group_ids = [aws_security_group.dashboard_build[0].id]
  }

  logs_config {
    cloudwatch_logs {
      group_name = aws_cloudwatch_log_group.dashboard_build[0].name
    }
  }

  depends_on = [aws_iam_role_policy.dashboard_build]
}
