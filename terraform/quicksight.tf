############################################
# Optional: QuickSight over the Gold marts (enable_quicksight = true)
#
# Prerequisite (one-time, console): subscribe to QuickSight in this account and
# region. QuickSight then queries Athena as its service role, which gets
# read-only access to the Gold data, the Athena results bucket and the CMK below.
# Datasets use DIRECT_QUERY, so they always show the latest dbt build and cost
# no SPICE capacity.
############################################
locals {
  quicksight_datasets = {
    profit_before_tax = {
      table = "fct_profit_before_tax"
      columns = {
        reporting_quarter             = "STRING"
        valuation_date                = "DATETIME"
        entity_code                   = "STRING"
        insurance_revenue_gbp         = "DECIMAL"
        insurance_service_result_gbp  = "DECIMAL"
        net_reinsurance_result_gbp    = "DECIMAL"
        net_investment_result_gbp     = "DECIMAL"
        other_income_gbp              = "DECIMAL"
        non_attributable_expenses_gbp = "DECIMAL"
        profit_before_tax_gbp         = "DECIMAL"
      }
    }
    solvency_position = {
      table = "fct_solvency_position"
      columns = {
        reporting_quarter             = "STRING"
        valuation_date                = "DATETIME"
        entity_code                   = "STRING"
        total_own_funds_gbp           = "DECIMAL"
        eligible_own_funds_gbp        = "DECIMAL"
        scr_gbp                       = "DECIMAL"
        mcr_gbp                       = "DECIMAL"
        surplus_over_scr_gbp          = "DECIMAL"
        solvency_ratio                = "DECIMAL"
        solvency_ratio_before_tiering = "DECIMAL"
        mcr_coverage_ratio            = "DECIMAL"
      }
    }
    solvency_ratio_drivers = {
      table = "fct_solvency_ratio_drivers"
      columns = {
        reporting_quarter      = "STRING"
        valuation_date         = "DATETIME"
        entity_code            = "STRING"
        driver                 = "STRING"
        driver_group           = "STRING"
        ratio_impact           = "DECIMAL"
        opening_solvency_ratio = "DECIMAL"
        closing_solvency_ratio = "DECIMAL"
      }
    }
    csm_rollforward = {
      table = "fct_ifrs17_csm_rollforward"
      columns = {
        reporting_quarter            = "STRING"
        valuation_date               = "DATETIME"
        entity_code                  = "STRING"
        product_code                 = "STRING"
        measurement_model            = "STRING"
        profitability_group          = "STRING"
        group_of_contracts_id        = "STRING"
        csm_opening_gbp              = "DECIMAL"
        csm_new_business_gbp         = "DECIMAL"
        csm_interest_accretion_gbp   = "DECIMAL"
        csm_changes_in_estimates_gbp = "DECIMAL"
        csm_release_gbp              = "DECIMAL"
        csm_closing_gbp              = "DECIMAL"
      }
    }
    actual_vs_expected = {
      table = "fct_actual_vs_expected"
      columns = {
        reporting_quarter     = "STRING"
        valuation_date        = "DATETIME"
        entity_code           = "STRING"
        product_code          = "STRING"
        group_of_contracts_id = "STRING"
        expected_claims_gbp   = "DECIMAL"
        actual_claims_gbp     = "DECIMAL"
        claims_variance_gbp   = "DECIMAL"
        expense_variance_gbp  = "DECIMAL"
        premium_variance_gbp  = "DECIMAL"
      }
    }
  }

  quicksight_read_actions = [
    "quicksight:DescribeDataSet", "quicksight:DescribeDataSetPermissions", "quicksight:PassDataSet",
    "quicksight:DescribeIngestion", "quicksight:ListIngestions",
  ]
  quicksight_owner_actions = concat(local.quicksight_read_actions, [
    "quicksight:UpdateDataSet", "quicksight:DeleteDataSet", "quicksight:CreateIngestion",
    "quicksight:CancelIngestion", "quicksight:UpdateDataSetPermissions",
  ])
}

data "aws_iam_role" "quicksight_service" {
  count = var.enable_quicksight ? 1 : 0
  name  = "aws-quicksight-service-role-v0"
}

data "aws_iam_policy_document" "quicksight" {
  statement {
    sid       = "Athena"
    actions   = ["athena:StartQueryExecution", "athena:GetQueryExecution", "athena:GetQueryResults", "athena:StopQueryExecution", "athena:GetWorkGroup", "athena:ListWorkGroups", "athena:ListDataCatalogs", "athena:GetDataCatalog", "athena:ListDatabases", "athena:ListTableMetadata", "athena:GetTableMetadata"]
    resources = ["*"]
  }
  statement {
    sid       = "GlueCatalogReadGold"
    actions   = ["glue:GetDatabase", "glue:GetDatabases", "glue:GetTable", "glue:GetTables", "glue:GetPartition", "glue:GetPartitions", "glue:BatchGetPartition"]
    resources = [local.glue_catalog_arn, local.glue_db_arns.gold, local.glue_table_arns.gold]
  }
  statement {
    sid       = "ReadGold"
    actions   = ["s3:GetObject", "s3:ListBucket", "s3:GetBucketLocation"]
    resources = [local.bucket_arns.gold, "${local.bucket_arns.gold}/*"]
  }
  statement {
    sid       = "AthenaResults"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:ListBucket", "s3:GetBucketLocation", "s3:AbortMultipartUpload", "s3:ListBucketMultipartUploads", "s3:ListMultipartUploadParts"]
    resources = [local.bucket_arns.athena, "${local.bucket_arns.athena}/*"]
  }
  statement {
    sid       = "Kms"
    actions   = ["kms:Decrypt", "kms:GenerateDataKey*", "kms:DescribeKey"]
    resources = [aws_kms_key.pipeline.arn]
  }
}

resource "aws_iam_policy" "quicksight" {
  count  = var.enable_quicksight ? 1 : 0
  name   = "${local.name}-quicksight-gold-read"
  policy = data.aws_iam_policy_document.quicksight.json
}

resource "aws_iam_role_policy_attachment" "quicksight" {
  count      = var.enable_quicksight ? 1 : 0
  role       = data.aws_iam_role.quicksight_service[0].name
  policy_arn = aws_iam_policy.quicksight[0].arn
}

resource "aws_quicksight_data_source" "athena" {
  count          = var.enable_quicksight ? 1 : 0
  data_source_id = "${local.name}-athena"
  name           = "${local.name} Athena (Gold)"
  type           = "ATHENA"

  parameters {
    athena {
      work_group = aws_athena_workgroup.pipeline.name
    }
  }

  permission {
    principal = var.quicksight_principal_arn
    actions = [
      "quicksight:DescribeDataSource", "quicksight:DescribeDataSourcePermissions", "quicksight:PassDataSource",
      "quicksight:UpdateDataSource", "quicksight:DeleteDataSource", "quicksight:UpdateDataSourcePermissions",
    ]
  }

  lifecycle {
    precondition {
      condition     = var.quicksight_principal_arn != null
      error_message = "Set quicksight_principal_arn when enable_quicksight = true."
    }
  }

  depends_on = [aws_iam_role_policy_attachment.quicksight]
}

resource "aws_quicksight_data_set" "gold" {
  for_each = var.enable_quicksight ? local.quicksight_datasets : {}

  data_set_id = "${local.name}-${replace(each.key, "_", "-")}"
  name        = "Actuarial - ${title(replace(each.key, "_", " "))}"
  import_mode = "DIRECT_QUERY"

  physical_table_map {
    physical_table_map_id = each.key
    custom_sql {
      data_source_arn = aws_quicksight_data_source.athena[0].arn
      name            = each.value.table
      sql_query       = "SELECT ${join(", ", keys(each.value.columns))} FROM \"${aws_glue_catalog_database.this["gold"].name}\".\"${each.value.table}\""

      dynamic "columns" {
        for_each = each.value.columns
        content {
          name = columns.key
          type = columns.value
        }
      }
    }
  }

  permissions {
    principal = var.quicksight_principal_arn
    actions   = local.quicksight_owner_actions
  }
}
