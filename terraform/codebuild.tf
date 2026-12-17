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
