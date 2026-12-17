resource "aws_athena_workgroup" "pipeline" {
  name          = local.name
  force_destroy = var.force_destroy_buckets

  configuration {
    enforce_workgroup_configuration    = true
    publish_cloudwatch_metrics_enabled = true
    bytes_scanned_cutoff_per_query     = var.athena_bytes_scanned_cutoff

    engine_version {
      selected_engine_version = "Athena engine version 3"
    }

    result_configuration {
      output_location = "s3://${aws_s3_bucket.this["athena"].id}/results/"
      encryption_configuration {
        encryption_option = "SSE_KMS"
        kms_key_arn       = aws_kms_key.pipeline.arn
      }
    }
  }
}

# dbt gets its own workgroup. A workgroup that enforces its settings makes
# Athena write every CTAS table under <output location>/tables/, ignoring dbt's
# own location. In the pipeline workgroup that is the query-results bucket,
# which expires objects after 30 days, so Gold would silently lose its data.
# This workgroup is enforced too (same KMS encryption and bytes-scanned cap),
# but its output location is the Gold bucket, so Gold tables live in Gold.
# Only the dbt CodeBuild role may use it (see iam.tf).
resource "aws_athena_workgroup" "dbt" {
  name          = "${local.name}-dbt"
  force_destroy = var.force_destroy_buckets

  configuration {
    enforce_workgroup_configuration    = true
    publish_cloudwatch_metrics_enabled = true
    bytes_scanned_cutoff_per_query     = var.athena_bytes_scanned_cutoff

    engine_version {
      selected_engine_version = "Athena engine version 3"
    }

    result_configuration {
      output_location = "s3://${aws_s3_bucket.this["gold"].id}/${local.prefixes.dbt_gold}"
      encryption_configuration {
        encryption_option = "SSE_KMS"
        kms_key_arn       = aws_kms_key.pipeline.arn
      }
    }
  }
}

# Saved queries over the Gold marts (visible in the Athena console).
resource "aws_athena_named_query" "gold" {
  for_each = {
    group_pbt_by_quarter       = "group_pbt_by_quarter.sql"
    solvency_ratio_walk        = "solvency_ratio_walk.sql"
    csm_rollforward_by_entity  = "csm_rollforward_by_entity.sql"
    claims_actual_vs_expected  = "claims_actual_vs_expected.sql"
    own_funds_tiering_headroom = "own_funds_tiering_headroom.sql"
  }

  name      = "${local.name}-${each.key}"
  workgroup = aws_athena_workgroup.pipeline.id
  database  = aws_glue_catalog_database.this["gold"].name
  query     = file("${path.module}/../sql/${each.value}")
}
