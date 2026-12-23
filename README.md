# Actuarial Data Platform on AWS, provisioned with Terraform

An end-to-end AWS data platform for **actuarial reporting under IFRS 17 and Solvency II**. It surfaces **profit before tax (PBT)**, the **contractual service margin (CSM)**, **own funds**, **actual versus expected** experience and the **drivers of the solvency ratio** for a five-entity insurance group.

- **Data:** synthetic policy admin, claims, finance and valuation data at production-like volume (~491k policies, ~12M premium transactions, ~1M claim payments).
- **Pipeline:** the data moves through a **medallion architecture** (Bronze, Silver, Gold) on S3, Glue, Lambda, Athena and **dbt**. **AWS Step Functions** orchestrates it on a recurring schedule, with a **data quality gate** and **SNS** alerts.
- **Consumers:**
  - a **React dashboard** on **Amazon EKS**;
  - optional **QuickSight** datasets;
  - a **data agent**: Claude answers plain-English questions by writing SQL against Athena.

All infrastructure is defined as code with **Terraform**. No credentials, keys or personal data are stored in this repository (see [SECURITY.md](SECURITY.md)).

---

## Architecture

![Actuarial Data Platform architecture](docs/architecture.png)

Gold is built by dbt and queried through **Amazon Athena**, which feeds **Amazon QuickSight**, the **React dashboard on Amazon EKS** and the data agent. A scripted starting point for this diagram is [docs/generate_architecture_diagram.py](docs/generate_architecture_diagram.py) (`pip install diagrams pillow`).

### Orchestration: the Step Functions state machine

![Step Functions state machine graph](docs/state-machine.png)

One state machine runs every load. `RouteTrigger` sends a file uploaded to `landing/` through `ValidateUpload` (rejected files go to `NotifyUploadRejected`); a scheduled or manual run starts with `IngestPolicyAdminFeed`. Both paths then run Bronze to Silver in parallel (valuation Lambda, Glue Spark job, Glue crawler), the data quality gate, and the dbt Gold build in CodeBuild. Every failure path publishes an SNS alert before `PipelineFailed`; a clean run ends with `NotifySuccess`.

<details>
<summary>Text version</summary>

```
              ┌──────────────────────────── AWS Step Functions (state machine) ─────────────────────────────┐
 EventBridge ─▶│ Feed Lambda ─▶ Wait ─▶ ┌ Parallel ───────────────────────────┐ ─▶ DQ Lambda ─▶ Choice ─▶ CodeBuild │
 (rate 6h,     │ (policy admin          │ Lambda: valuation JSON → Parquet    │    (Athena)        │     (dbt build)│
  off by       │  JSONL + market data)  │ Glue Spark: CSV + feed → Silver     │               fail │         │      │
  default)     │                        │ Glue crawler: bronze.raw_* tables   │                    ▼         ▼      │
               │                        └─────────────────────────────────────┘                   SNS ◀──────┘      │
               └────────────────────────────────────────────────────────────────────────────────────────────────────┘

 Policy admin / claims / finance extracts (CSV) ─┐
 Policy admin feed (hourly JSONL)               ├─▶ S3 BRONZE ─▶ S3 SILVER (Parquet) ─▶ S3 GOLD (dbt marts) ─▶ Athena
 Valuation engine: IFRS 17 + Solvency II (JSON) │                                                              │
 Market data: FX rates, yield curves (JSON)    ─┘                    Glue Data Catalog                ┌────────┼─────────┐
                                                                                                    EKS     QuickSight  Data agent
                                                                                                 (React)              (Claude)
```

</details>

### Layers

| Layer | Built by | Contents |
|---|---|---|
| **Bronze** | uploads + feed Lambda | `actuarial/raw/<table>/entity=XX/` CSV extracts (policies, premium transactions, claims, claim payments, expenses) |
| | | `actuarial/feeds/policy_admin/entity=XX/date=/hour=/` hourly JSON Lines feed |
| | | `actuarial/valuation/{ifrs17,solvency2}/valuation_date=/entity=XX/` valuation engine output |
| | | `actuarial/market_data/`, `actuarial/reference/`: FX rates, yield curves, entities, products |
| **Silver** | Glue Spark job + Lambda | 15 typed, deduplicated Parquet tables (newest version of each record wins), each with `_processed_at` |
| **Gold** | dbt on Athena (CodeBuild) | Staging views, intermediate models and these marts: `fct_profit_before_tax`, `fct_ifrs17_csm_rollforward`, `fct_ifrs17_insurance_service_result`, `fct_actual_vs_expected`, `fct_solvency_position`, `fct_solvency_ratio_drivers`, `fct_scr_breakdown`, `fct_own_funds_movement`, plus dimensions and a semantic layer |

### Business rules the Gold layer encodes

These are the rules a naive query gets wrong. They are documented in [dbt/models/marts/schema.yml](dbt/models/marts/schema.yml), which the agent reads.

- **FX:** balance-sheet items (CSM, own funds, SCR) convert at the quarter's **closing** rate; P&L items convert at the **average** rate.
- **Premium cash** is `COLLECTED + REVERSAL`. `WRITTEN` rows are accounting entries for the same premium. Under IFRS 17, premiums received are not revenue.
- **Surrenders are investment components.** They are excluded from insurance revenue and from insurance service expenses.
- **Solvency ratio** = **eligible** own funds / SCR, after the tiering limits:
  - restricted Tier 1 ≤ 25% of unrestricted Tier 1;
  - Tier 3 ≤ 15% of SCR;
  - Tier 2 + Tier 3 ≤ 50% of SCR.
  - The **group** ratio is total eligible own funds / total SCR in GBP, never an average of entity ratios.
- **MCR** = max(min(linear MCR, 45% SCR), 25% SCR, absolute floor).
- **PBT** = insurance service result + net reinsurance + investment income − insurance finance expense + other income − non-attributable overheads.

The synthetic data contains recognisable events, so the dashboard has something to explain:

- 2022 UK excess mortality and the gilt crisis
- 2023 UK motor claims inflation
- 2024 storm and 2025 hail catastrophes
- a Tier 2 debt issuance and a mass-lapse shock in Ireland
- a 2026 UK longevity assumption release

### AWS resources created by Terraform

| File | Resources |
|---|---|
| `s3.tf` | 5 data buckets (bronze, silver, gold, script, athena): private, SSE-KMS, versioned, TLS-only, lifecycle rules, access-logged to a sixth log bucket |
| `kms.tf` | One customer-managed key with rotation (S3, SNS, Secrets Manager, Logs, Athena, CodeBuild, ECR, EKS secrets) |
| `lambda.tf` | 4 Lambdas: policy admin feed, upload intake, valuation JSON → Parquet, data quality gate |
| `glue.tf` | 3 catalog databases, the Bronze crawler, the Bronze → Silver Spark job |
| `codebuild.tf` | CodeBuild projects for `dbt build` (Gold) and for seeding the synthetic data into Bronze |
| `athena.tf` | Workgroup (engine v3, enforced encrypted results, per-query scan limit) and saved queries from `sql/` |
| `stepfunctions.tf` | The state machine, its logging, and an EventBridge schedule (disabled by default) |
| `uploads.tf` | S3 → EventBridge trigger on the landing zone and the upload intake Lambda's role |
| `sns.tf`, `secrets.tf` | Encrypted alert topic; Secrets Manager container for the Anthropic API key |
| `iam.tf` | One least-privilege role per component |
| `dashboard.tf` | *(optional, `enable_dashboard`)* VPC, EKS Auto Mode cluster, ECR repository, Pod Identity role, and the CodeBuild project that builds and deploys the dashboard |
| `quicksight.tf` | *(optional, `enable_quicksight`)* Athena data source and five direct-query datasets |

---

## Repository layout

```
scripts/generate_insurance_data.py   synthetic backfill (deterministic; --scale), run in CodeBuild by make seed
src/lambdas/policy_admin_feed/       recurring feed into Bronze
src/lambdas/actuarial_json_to_parquet/  valuation, market and reference JSON -> Silver
src/lambdas/data_quality/            Athena checks + actuarial controls (CSM roll-forward, tiers, FX coverage)
src/glue_jobs/                       Spark: CSV extracts + feed -> Silver
dbt/                                 Gold layer: models, tests, docs, semantic layer, buildspec.yml
agent/                               data agent (Claude + Athena), ground-truth answers
dashboard/                           FastAPI backend, React frontend, Dockerfile, buildspec, Kubernetes manifests
sql/                                 saved Athena queries
terraform/                           all infrastructure
```

---

## Quick start

### 0. Prerequisites
Terraform ≥ 1.10, AWS CLI v2 and an AWS account. That's all. Everything else runs **in AWS**:

- **AWS CodeBuild** generates the synthetic data straight into S3;
- **dbt** runs in CodeBuild;
- the dashboard image is built and deployed to EKS by CodeBuild inside the VPC, from ECR Public base images.

No Docker, kubectl, Node or local data generation is needed.

### 1. Provide AWS credentials (outside the repo)

```bash
# A) Recommended: named profile or SSO, stored in ~/.aws (outside the repo)
aws configure --profile yt-pipeline && export AWS_PROFILE=yt-pipeline
# B) A git-ignored .env file, loaded automatically by the Makefile
cp .env.example .env
make whoami          # confirm the account before deploying
```

### 2. Configure and deploy the pipeline

```bash
cp terraform/terraform.tfvars.example terraform/terraform.tfvars   # set allowed_account_ids, alert_email
make state-bucket   # one-time: hardened, encrypted S3 bucket for Terraform state
make init plan apply
```

### 3. Seed the data (in AWS)

```bash
make seed            # CodeBuild generates ~13M rows (~160 MB gzipped) into the Bronze bucket, ~3 min
                     # SCALE=0.05 make seed   for a quick, small run
```

### 4. Run the pipeline

```bash
make run             # feed -> Silver -> DQ gate -> dbt Gold, then an SNS success message
```

**Uploads trigger it too.** A CSV dropped in `s3://<bronze>/landing/<table>/` (from the dashboard's *Data uploads* tab, the console or `aws s3 cp`) starts the pipeline through S3 → EventBridge → Step Functions. The upload intake Lambda validates it (exact header, known entities, typed values) and promotes it into `actuarial/raw/<table>/entity=UPLOADS/`, or moves it to `rejected/` with the reason and alerts by SNS. Then Silver, the DQ gate and Gold rebuild, so every layer is back in sync. A row whose key already exists replaces the backfill version. Back-to-back uploads queue for the Glue job instead of failing.

Set `enable_schedule = true` to run it every 6 hours. Each run adds a new batch from the policy admin feed. `make gold` rebuilds and tests only the Gold layer (dbt in CodeBuild).

### 5. Explore

- **Athena:** use the saved queries in the workgroup (group PBT, solvency ratio walk, CSM roll-forward, A vs E, tiering headroom).
- **dbt:** `make gold` runs it in CodeBuild. To run it from your machine instead: `eval "$(make -s dbt-env)" && make dbt-build`.
- **Data agent:**
  ```bash
  pip install -r agent/requirements.txt
  ant auth login                     # or set ANTHROPIC_API_KEY
  eval "$(make -s agent-env)"
  python agent/data_agent.py "What is UKG's Solvency II ratio at 2026Q3?"            # Silver only, no definitions
  python agent/data_agent.py "What is UKG's Solvency II ratio at 2026Q3?" --context  # Gold + dbt definitions
  make agent-check ARGS=--agent      # score both modes against agent/answers.sql
  ```
- **Dashboard locally:** `make dashboard-local` runs the API and the React app on http://127.0.0.1:5173 against the deployed AWS resources, using your AWS profile. It is the same code as the EKS deployment, including uploads, pipeline runs and reconciliation.

The agent uses `claude-opus-5-5` with adaptive thinking. Server-side refusal fallbacks are enabled. The agent only runs read-only `SELECT` queries.

### 6. Optional: dashboard on EKS

```hcl
# terraform.tfvars
enable_dashboard        = true
dashboard_allowed_cidrs = ["<your-ip>/32"]
```

```bash
make plan apply
make api-key            # Anthropic key for "Ask the data" (hidden prompt, stored in Secrets Manager)
make dashboard-deploy   # CodeBuild: builds the image, pushes to ECR, deploys to EKS; prints the URL
```

The deploy job runs inside the VPC and reaches the Kubernetes API through its private endpoint. The image tag is the build number (ECR tags are immutable). After changing the dashboard code, run `make plan apply` (it re-uploads the source), then `make dashboard-deploy`.

#### Start and pause: pay nothing when you're not using it

```bash
make pause    # stop all spend (~15 min); data and code are kept
make start    # bring everything back and print the dashboard URL (~20-25 min)
make status   # what is on, the URL, the hourly cost
```

The same commands are available as `scripts/pause.sh` and `scripts/start.sh`.

- **Pause** stops running pipeline work (Step Functions, Glue, CodeBuild), switches off the schedule and upload triggers (files uploaded while paused wait in `landing/`), deletes the dashboard so AWS removes its load balancer, and removes the EKS cluster, its nodes, the VPC and the NAT gateway.
- **Kept while paused:** all S3 data, the Glue catalog, Lambda code, IAM roles and the dashboard images. You pay only for storage and the fixed KMS key and secret, about $2-3 a month at this data volume.
- **Start** switches the triggers back on, recreates the EKS stack and deploys the dashboard. `scripts/start.sh --no-dashboard` turns on only the pipeline (no EKS); use `make dashboard-local` for the UI then.
- The load balancer's address changes on every start, so use the URL it prints. The switch position is saved in `terraform/runtime.auto.tfvars` (git-ignored), so a later `make apply` doesn't undo it.

### 7. Optional: QuickSight
Subscribe to QuickSight in the console once. Then set `enable_quicksight = true` and `quicksight_principal_arn`, and apply. The datasets query the Gold marts directly, so they always show the latest dbt build.

### 8. Tear down

```bash
make destroy
```

With `environment = "dev"`, buckets are force-destroyed and the secret is deleted immediately.

---

## Configuration

Key variables (see [`terraform/variables.tf`](terraform/variables.tf) for all of them):

| Variable | Default | Purpose |
|---|---|---|
| `aws_region` | `ap-southeast-2` | Deployment region |
| `environment` | `dev` | `dev`, `staging` or `prod` (used in names) |
| `allowed_account_ids` | `[]` | Guard rail against deploying to the wrong account |
| `enable_schedule` / `schedule_expression` | `false` / `rate(6 hours)` | Recurring runs |
| `feed_scale` | `1.0` | Size of each policy admin feed batch |
| `alert_email` | `null` | SNS e-mail alerts (set only in git-ignored tfvars) |
| `glue_number_of_workers` / `glue_timeout_minutes` | `4` / `60` | Spark sizing and cost guard rail |
| `dq_min_row_count` / `dq_max_null_percent` / `dq_freshness_hours` | `10` / `5` / `48` | Data quality gate thresholds |
| `enable_dashboard` / `dashboard_allowed_cidrs` | `false` / `[]` | EKS dashboard and who can reach it |
| `enable_quicksight` / `quicksight_principal_arn` | `false` / `null` | QuickSight datasets |
| `aws_sdk_pandas_layer_arn` | built from version | AWS SDK for pandas layer for the two pandas Lambdas |

> **AWS SDK for pandas layer:** the JSON → Parquet and data quality Lambdas use the AWS-managed `AWSSDKPandas-Python312` layer. If `apply` reports that the layer version doesn't exist in your region, set `aws_sdk_pandas_layer_arn` to the ARN for your region from <https://aws-sdk-pandas.readthedocs.io/en/stable/layers.html>.

### Rough cost (dev, on demand)

Each pipeline run costs well under $1:

- a Glue job at 4 × G.1X for a few minutes: about $0.30 to $0.60;
- a small CodeBuild run of dbt: about $0.05 (seeding the data once costs about the same);
- Lambda, Athena and S3: pennies.

Fixed monthly costs are the KMS key (about $1) and the secret (about $0.40). The schedule is **off** by default.

Keep `eks_kubernetes_version` in EKS standard support: a version in extended support adds $0.60/hour. The optional EKS dashboard costs roughly **$0.25 to $0.35/hour** while it's up (EKS control plane, Auto Mode nodes, NAT gateway, load balancer), about $6 to $8 a day if left on. Run `make pause` when you're done; while paused, the hourly cost is zero. QuickSight is billed per user.

---

## Design highlights

- **dbt on Athena for Gold.** Every IFRS 17 and Solvency II rule lives in version-controlled SQL with tests, including:
  - CSM roll-forward balances;
  - CSM never negative;
  - eligible own funds ≤ total;
  - solvency drivers reconcile to the ratio change;
  - expense allocation reconciles to the ledger.

  Any failing test fails the pipeline.
- **A data quality gate before Gold.** It checks row counts, nulls, freshness, referential integrity, the CSM roll-forward, own-funds tiers and FX coverage. Gold is refreshed only when every check passes.
- **Idempotent and replayable.** Silver is a full refresh, deduplicated to the newest version of each record. The feed is deterministic per batch, so retries overwrite rather than duplicate.
- **Semantic layer as the contract.** The dashboard, QuickSight and the data agent all read the same documented marts and metric definitions.
- **AWS end to end:** data generation, transformation, dbt, image builds and deployments all run in AWS (CodeBuild, Glue, Lambda, Step Functions). Your laptop only runs Terraform and the AWS CLI.
- **Least privilege everywhere:**
  - one IAM role per component;
  - dbt can write only Gold;
  - the dashboard pod (via EKS Pod Identity) is read-only.
- **Secrets stay out of Terraform.** The Anthropic key is written out of band to Secrets Manager.
- **Failures fail loudly.** Every failure branch sends an SNS alert, then ends in a `Fail` state.
- **CI:**
  - gitleaks;
  - terraform fmt/validate and a Trivy IaC scan;
  - a Python compile check and `dbt parse`;
  - the React type-check and build.

## Data

All data is **synthetic**, generated by [scripts/generate_insurance_data.py](scripts/generate_insurance_data.py) with a fixed seed. Company and policyholder names are fictitious, and no real personal data is used.
