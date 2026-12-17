############################################
# dbt -> Gold layer
#
# The dbt project (../dbt) is zipped and uploaded to the script bucket. Step
# Functions runs this CodeBuild project after the data quality gate passes;
# `dbt build` creates the Gold marts on Athena and runs every dbt test. A failing
# test fails the build, which fails the pipeline and sends an SNS alert.
############################################
data "archive_file" "dbt_project" {
  type        = "zip"
  source_dir  = "${path.module}/../dbt"
  output_path = "${path.module}/build/dbt_project.zip"
  excludes    = ["target", "target/**", "logs", "logs/**", "dbt_packages", "dbt_packages/**", ".user.yml"]
}

resource "aws_s3_object" "dbt_project" {
  bucket      = aws_s3_bucket.this["script"].id
  key         = "${local.prefixes.dbt_code}dbt_project.zip"
  source      = data.archive_file.dbt_project.output_path
  source_hash = data.archive_file.dbt_project.output_md5

  depends_on = [aws_s3_bucket_server_side_encryption_configuration.this]
}

resource "aws_cloudwatch_log_group" "codebuild_dbt" {
  name              = "/aws/codebuild/${local.dbt_project_name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.pipeline.arn
}

resource "aws_codebuild_project" "dbt" {
  name           = local.dbt_project_name
  description    = "Runs dbt build (models + tests) for the Gold layer on Athena"
  service_role   = aws_iam_role.codebuild_dbt.arn
  build_timeout  = 60
  encryption_key = aws_kms_key.pipeline.arn

  source {
    type      = "S3"
    location  = "${aws_s3_bucket.this["script"].id}/${aws_s3_object.dbt_project.key}"
    buildspec = "buildspec.yml"
  }

  artifacts {
    type = "NO_ARTIFACTS"
  }

  environment {
    type         = "LINUX_CONTAINER"
    compute_type = var.codebuild_compute_type
    image        = "aws/codebuild/amazonlinux2-x86_64-standard:5.0"

    environment_variable {
      name  = "DBT_GOLD_DATABASE"
      value = aws_glue_catalog_database.this["gold"].name
    }
    environment_variable {
      name  = "DBT_SILVER_DATABASE"
      value = aws_glue_catalog_database.this["silver"].name
    }
    environment_variable {
      name  = "DBT_ATHENA_WORKGROUP"
      value = aws_athena_workgroup.pipeline.name
    }
    environment_variable {
      name  = "DBT_S3_STAGING_DIR"
      value = "s3://${aws_s3_bucket.this["athena"].id}/dbt/"
    }
    environment_variable {
      name  = "DBT_S3_DATA_DIR"
      value = "s3://${aws_s3_bucket.this["gold"].id}/${local.prefixes.dbt_gold}"
    }
  }

  logs_config {
    cloudwatch_logs {
      group_name = aws_cloudwatch_log_group.codebuild_dbt.name
    }
  }

  depends_on = [aws_iam_role_policy.codebuild_dbt]
}

############################################
# Synthetic data seed: generates the backfill in AWS and writes it to Bronze
# (make seed). Nothing is generated or uploaded from a laptop.
############################################
data "archive_file" "seed_source" {
  type        = "zip"
  output_path = "${path.module}/build/seed_source.zip"

  source {
    content  = file("${path.module}/../scripts/generate_insurance_data.py")
    filename = "scripts/generate_insurance_data.py"
  }
  source {
    content  = file("${path.module}/../requirements-data.txt")
    filename = "requirements-data.txt"
  }
  source {
    content  = <<-YAML
      version: 0.2
      phases:
        install:
          runtime-versions:
            python: 3.12
          commands:
            - pip install --quiet -r requirements-data.txt
        build:
          commands:
            - python scripts/generate_insurance_data.py --out /tmp/insurance --scale "$SEED_SCALE"
            - aws s3 sync /tmp/insurance/actuarial "s3://$BRONZE_BUCKET/actuarial" --only-show-errors --no-progress
            - echo "Seeded s3://$BRONZE_BUCKET/actuarial at scale $SEED_SCALE"
    YAML
    filename = "buildspec.yml"
  }
}

resource "aws_s3_object" "seed_source" {
  bucket      = aws_s3_bucket.this["script"].id
  key         = "seed/seed_source.zip"
  source      = data.archive_file.seed_source.output_path
  source_hash = data.archive_file.seed_source.output_md5

  depends_on = [aws_s3_bucket_server_side_encryption_configuration.this]
}

resource "aws_cloudwatch_log_group" "seed" {
  name              = "/aws/codebuild/${local.name}-data-seed"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.pipeline.arn
}

resource "aws_iam_role" "seed" {
  name               = "${local.name}-data-seed-role"
  assume_role_policy = data.aws_iam_policy_document.assume["codebuild"].json
}

data "aws_iam_policy_document" "seed" {
  statement {
    sid       = "ReadSource"
    actions   = ["s3:GetObject", "s3:GetObjectVersion"]
    resources = ["${local.bucket_arns.script}/seed/*"]
  }
  statement {
    sid       = "ListBronze"
    actions   = ["s3:ListBucket"]
    resources = [local.bucket_arns.bronze]
  }
  statement {
    sid       = "WriteBronze"
    actions   = ["s3:PutObject", "s3:GetObject", "s3:AbortMultipartUpload"]
    resources = ["${local.bucket_arns.bronze}/actuarial/*"]
  }
  statement {
    sid       = "Kms"
    actions   = local.kms_use_actions
    resources = [aws_kms_key.pipeline.arn]
  }
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.seed.arn}:*"]
  }
}

resource "aws_iam_role_policy" "seed" {
  name   = "inline"
  role   = aws_iam_role.seed.id
  policy = data.aws_iam_policy_document.seed.json
}

resource "aws_codebuild_project" "seed" {
  name           = "${local.name}-data-seed"
  description    = "Generates the synthetic insurance backfill and writes it to the Bronze bucket"
  service_role   = aws_iam_role.seed.arn
  build_timeout  = 30
  encryption_key = aws_kms_key.pipeline.arn

  source {
    type      = "S3"
    location  = "${aws_s3_bucket.this["script"].id}/${aws_s3_object.seed_source.key}"
    buildspec = "buildspec.yml"
  }

  artifacts {
    type = "NO_ARTIFACTS"
  }

  environment {
    type         = "LINUX_CONTAINER"
    compute_type = "BUILD_GENERAL1_MEDIUM" # 7 GB RAM; the full-scale generator peaks around 1.5 GB
    image        = "aws/codebuild/amazonlinux2-x86_64-standard:5.0"

    environment_variable {
      name  = "BRONZE_BUCKET"
      value = aws_s3_bucket.this["bronze"].id
    }
    environment_variable {
      name  = "SEED_SCALE"
      value = tostring(var.seed_scale)
    }
  }

  logs_config {
    cloudwatch_logs {
      group_name = aws_cloudwatch_log_group.seed.name
    }
  }

  depends_on = [aws_iam_role_policy.seed]
}
