# YouTube Trending Data Pipeline on AWS, provisioned with Terraform

An end-to-end, serverless data pipeline on AWS. It ingests YouTube trending-video data, refines it through a **medallion architecture** (Bronze, Silver, Gold), checks it at a **data quality gate**, and serves analytics through **Athena**. **AWS Step Functions** orchestrates every step.

All infrastructure is defined as code with **Terraform**. No credentials, keys or personal data are stored in this repository (see [SECURITY.md](SECURITY.md)).

> The architecture is modeled on the reference project
> [darshilparmar/youtube-data-piepline-aws-s3-lambda-glue-athena-stepfunction](https://github.com/darshilparmar/youtube-data-piepline-aws-s3-lambda-glue-athena-stepfunction),
> which provisions the same pipeline by hand with the AWS CLI. This repository rebuilds it as Terraform and fixes several functional issues along the way (listed [below](#differences-from-the-reference-project)).

---

## Architecture

```
                 ┌──────────────────────── AWS Step Functions (state machine) ───────────────────────┐
 EventBridge ──▶ │                                                                                    │
 (optional,      │  Ingest Lambda ─▶ Wait ─▶ ┌ Parallel ─────────────────────┐ ─▶ DQ Lambda ─▶ Choice │
  rate 6h)       │  (YouTube API)            │ json_to_parquet Lambda (ref)  │    (Athena)      │     │
                 │                           │ Glue: bronze_to_silver (Spark)│            pass  │ fail│
                 │                           └───────────────────────────────┘                  ▼     │
                 │                                                    Glue: silver_to_gold ─▶ SNS  │
                 └────────────────────────────────────────────────────────────────────────────────────┘

 YouTube Data API v3 ─┐
                      ├─▶ S3 BRONZE (raw JSON / CSV) ─▶ S3 SILVER (Parquet) ─▶ S3 GOLD (Parquet) ─▶ Athena / QuickSight
 Kaggle CSV backfill ─┘          │                           │                        │
                                 └──── Glue Data Catalog: <prefix>_bronze / _silver / _gold ──┘
```

| Layer | Storage | Contents |
|---|---|---|
| **Bronze** | `s3://…-bronze-…/youtube/raw_statistics/region=xx/` | Kaggle CSV backfill |
| | `…/youtube/raw_statistics_api/region=xx/date=…/hour=…/` | Raw YouTube API JSON (top 50 trending per region) |
| | `…/youtube/raw_statistics_reference_data/region=xx/` | Category-ID JSON |
| **Silver** | `silver.clean_statistics` | Unified, typed, deduplicated stats with `like_ratio` and `engagement_rate` |
| | `silver.clean_reference_data` | Category ID to name mapping per region |
| **Gold** | `gold.trending_analytics` | Daily totals per region |
| | `gold.channel_analytics` | Channel performance with `rank_in_region` |
| | `gold.category_analytics` | Category trends with `view_share_pct` |

### AWS resources created by Terraform

| File | Resources |
|---|---|
| `s3.tf` | 5 buckets (bronze, silver, gold, script, athena): private, SSE-KMS, versioned, TLS-only, lifecycle rules; Glue scripts uploaded |
| `kms.tf` | One customer-managed key with key rotation, used for S3, SNS, Secrets Manager, CloudWatch Logs and Athena |
| `lambda.tf` | 3 Lambdas (ingestion, json_to_parquet, data_quality) and their encrypted log groups |
| `glue.tf` | 3 catalog databases, the bronze crawler, and 2 Spark jobs |
| `athena.tf` | Workgroup (enforced encrypted results location, per-query scan limit) and saved queries |
| `stepfunctions.tf` | The state machine, its logging, and an EventBridge schedule (disabled by default) |
| `sns.tf` | Encrypted alert topic, plus an optional e-mail subscription |
| `secrets.tf` | Secrets Manager container for the YouTube API key. The value is set out of band. |
| `iam.tf` | One least-privilege role per component |

---

## Repository layout

```
.
├── terraform/                 # All infrastructure as code
│   ├── *.tf
│   ├── templates/pipeline.asl.json.tftpl   # Step Functions definition
│   ├── terraform.tfvars.example            # copy to terraform.tfvars (git-ignored)
│   └── backend.hcl.example                 # optional remote state
├── src/
│   ├── lambdas/{youtube_ingestion,json_to_parquet,data_quality}/lambda_function.py
│   └── glue_jobs/{bronze_to_silver_statistics,silver_to_gold_analytics}.py
├── scripts/                   # fetch/upload sample data, set API key, run pipeline
├── sql/                       # Athena queries over Gold (also saved in the workgroup)
├── .github/workflows/ci.yml   # gitleaks, terraform fmt/validate, Trivy IaC scan
├── .pre-commit-config.yaml    # local secret scanning before every commit
├── .env.example               # template for local credentials (real .env is git-ignored)
└── Makefile
```

---

## Quick start

### 0. Prerequisites
- Terraform 1.10 or later, AWS CLI v2, Python 3, `make`
- An AWS account and an IAM identity with permission to create the resources above
- *(Optional)* A YouTube Data API v3 key from Google Cloud Console. Without one, the pipeline runs on the Kaggle backfill only.
- *(Recommended)* `pip install pre-commit && pre-commit install`

### 1. Provide AWS credentials (outside the repo)

Pick **one** option. None of them writes credentials into this repository.

```bash
# A) Recommended: named profile or SSO, stored in ~/.aws (outside the repo)
aws configure --profile yt-pipeline        # or: aws configure sso
export AWS_PROFILE=yt-pipeline

# B) Environment variables for the current shell only
export AWS_ACCESS_KEY_ID=...  AWS_SECRET_ACCESS_KEY=...  AWS_REGION=ap-south-1

# C) A git-ignored .env file, loaded automatically by the Makefile
cp .env.example .env   # then edit it
```

Run `make whoami` to confirm which account you are about to deploy into.

### 2. Configure and deploy

```bash
cp terraform/terraform.tfvars.example terraform/terraform.tfvars   # git-ignored; edit as needed
make init
make plan      # review the plan
make apply
```

### 3. Load data

```bash
make data      # downloads the Kaggle CSV/JSON for CA, GB, US, IN into ./data (git-ignored)
make upload    # copies them into the Bronze bucket
make api-key   # optional: store a YouTube API key (hidden prompt) to enable live ingestion
```

### 4. Run the pipeline

```bash
make run       # starts the state machine and waits for it to finish
```

Then open Athena, select workgroup `yt-data-pipeline-dev`, and query the Gold database. The saved queries are also in [`sql/`](sql/):

```sql
SELECT region, rank_in_region, channel_title, total_views
FROM yt_data_pipeline_gold_dev.channel_analytics
WHERE rank_in_region <= 10 ORDER BY region, rank_in_region;
```

### 5. Tear down

```bash
make destroy
```

With `environment = "dev"`, buckets are force-destroyed and the secret is deleted immediately.

---

## Configuration

Key variables (see [`terraform/variables.tf`](terraform/variables.tf) for all of them):

| Variable | Default | Purpose |
|---|---|---|
| `aws_region` | `ap-south-1` | Deployment region |
| `environment` | `dev` | `dev`, `staging` or `prod` (used in names) |
| `allowed_account_ids` | `[]` | Guard rail against deploying to the wrong account |
| `processing_regions` | `ca, gb, us, in` | Partitions processed into Silver |
| `youtube_regions` | 10 regions | Regions pulled live from the API |
| `enable_schedule` | `false` | Run the pipeline every `schedule_expression` |
| `alert_email` | `null` | SNS e-mail alerts (set only in git-ignored tfvars) |
| `aws_sdk_pandas_layer_arn` | built from version | AWS SDK for pandas layer for the two pandas Lambdas |
| `glue_number_of_workers` / `glue_timeout_minutes` | `2` / `30` | Cost guard rails |

> **AWS SDK for pandas layer:** `json_to_parquet` and `data_quality` use the AWS-managed `AWSSDKPandas-Python312` layer. If `apply` reports that the layer version doesn't exist in your region, set `aws_sdk_pandas_layer_arn` to the ARN listed for your region at <https://aws-sdk-pandas.readthedocs.io/en/stable/layers.html>.

### Rough cost (dev, on demand)
A run processes about 230 MB of CSV. That is two short Glue jobs at 2 × G.1X workers (about $0.15 to $0.30 per run), plus pennies for Lambda, Athena and S3. The KMS key costs about $1 per month and the secret about $0.40 per month. The schedule is **off** by default.

---

## Differences from the reference project

| Reference behavior | This repository |
|---|---|
| Manual AWS CLI provisioning, hard-coded account ID and SNS ARN | Everything in Terraform, with ARNs wired between resources |
| API key passed as a Lambda env var | Stored in Secrets Manager, read at runtime, never in Terraform state |
| One shared Lambda IAM role, broad policies | One least-privilege role per component |
| Kaggle CSV and API JSON mixed under one crawled table, which doesn't parse | Separate Bronze prefixes; the Glue job reads and unifies both formats explicitly |
| API rows dated with the job run time | Dated from the ingestion timestamp |
| `json_to_parquet` received no S3 keys from Step Functions, so it processed nothing | Picks the newest category file per region |
| Glue sinks appended on every run, creating duplicates | Full refresh (purge, then write), so reruns are idempotent |
| Failed runs still ended as "Succeeded" after notifying | Failure branches notify via SNS, then end in a `Fail` state |
| Default encryption only, no bucket hardening | SSE-KMS (CMK), public access blocked, TLS-only, versioning, lifecycle |
| No CI | CI runs gitleaks, terraform fmt/validate, a Trivy IaC scan, and a Python compile check |

## Data sources & licensing
- **Kaggle "Trending YouTube Video Statistics"** (CC0). It is downloaded on demand by `scripts/fetch_sample_data.sh` and never committed.
- **YouTube Data API v3**: subject to Google's API Terms of Service. Data contains only public video metadata.
