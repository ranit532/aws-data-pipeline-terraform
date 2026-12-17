# Security

This document is the security assessment for this repository and the infrastructure it deploys.

## 1. Secrets never enter the repository

| Secret | Where it lives | How it stays out of git |
|---|---|---|
| AWS access keys | `~/.aws/credentials`, AWS SSO, shell env vars, or a local `.env` | `.env`, `*.tfvars`, `credentials*` and `.aws/` are git-ignored. `providers.tf` contains no credentials. The provider uses the standard AWS credential chain. |
| Anthropic API key (data agent) | AWS Secrets Manager (encrypted with the pipeline CMK) | Terraform creates only the empty secret. `scripts/set_anthropic_api_key.sh` writes the value from a hidden prompt over stdin, so it never appears in files, shell history, the process list, plan output or Terraform state. The dashboard pod reads it at runtime through EKS Pod Identity. No key is baked into the container image. |
| Alert e-mail (PII) | `terraform/terraform.tfvars` | `*.tfvars` is git-ignored, and the variable is marked `sensitive`. |
| Terraform state | A dedicated S3 bucket (`make state-bucket`): SSE-KMS, versioned, all public access blocked, TLS-only, S3-native locking | Never on a workstation or in git. `backend.hcl` (which names the account) and `*.tfstate*` are git-ignored. |
| Account ID, region, CLI profile | `terraform/terraform.tfvars` and `~/.aws/config` | Git-ignored. Committed files use placeholders only. |
| Datasets | The Bronze bucket | Fully synthetic (no real policyholder data). Generated in AWS CodeBuild by `make seed`, never on a workstation or in git. |
| Dashboard deploy overlay | Generated inside the CodeBuild deploy job | Never written to a workstation or to git. |

### Defense in depth against accidental commits
1. **`.gitignore`** covers every file type listed above.
2. **pre-commit hooks** (`pre-commit install`) run before each commit: `gitleaks`, `detect-aws-credentials`, `detect-private-key`, and a check for large files.
3. **CI (`.github/workflows/ci.yml`)** runs `gitleaks` over the full history on every push and pull request, so a leak is caught even if the local hooks were skipped. A Trivy scan of all Terraform, Kubernetes manifests and the Dockerfile **fails the build on any HIGH or CRITICAL misconfiguration**.
4. **GitHub protections (enabled):** secret scanning with push protection, Dependabot alerts and security updates, weekly Dependabot version updates (`.github/dependabot.yml`), `CODEOWNERS`, and a ruleset that blocks deleting or force-pushing `master`.

### If a credential is ever exposed
1. **Deactivate or rotate it immediately** (IAM → Users → Security credentials, or revoke the key in the Anthropic Console). Removing it from git is not enough, because it stays in history and in forks.
2. Review CloudTrail for activity by that key.
3. Purge it from history with `git filter-repo`, then force-push.

## 2. Credential hygiene for deploying
- Prefer **AWS SSO or short-lived role credentials** over long-lived access keys.
- If you use access keys, create a **dedicated IAM user** for this project, scope it to the services it needs, rotate the keys regularly, and delete them when you are done.
- Set `allowed_account_ids` in `terraform.tfvars` so Terraform refuses to run against the wrong account.
- Don't paste access keys into chat tools, tickets or screenshots. Run `aws configure` locally instead.

## 3. Infrastructure controls deployed

| Area | Control |
|---|---|
| **Encryption at rest** | One customer-managed KMS key with annual rotation for S3 (with bucket keys), SNS, Secrets Manager, CloudWatch Logs, Lambda environment variables, Athena results, CodeBuild, ECR and EKS Kubernetes secrets |
| **Encryption in transit** | Every bucket policy denies requests where `aws:SecureTransport = false` |
| **S3 exposure** | All four Block Public Access settings on, `BucketOwnerEnforced` (no ACLs), versioning on, noncurrent versions expire after 30 days |
| **IAM** | Separate roles for each Lambda, Glue, CodeBuild (dbt), Step Functions, EventBridge, the dashboard pod and QuickSight. Policies are scoped to specific buckets, prefixes, catalog databases, functions, jobs, the topic and the key. The feed Lambda can only write its own Bronze prefixes. dbt can read Silver and write only Gold. The dashboard pod is read-only on Silver and Gold. Service trust policies require `aws:SourceAccount` (confused-deputy protection). |
| **Audit logging** | S3 server access logs for every data bucket go to a dedicated private, TLS-only log bucket (90-day retention). Lambdas have X-Ray tracing on. |
| **Logging** | Lambda and Step Functions logs are KMS-encrypted with fixed retention. Step Functions logs exclude execution data, so data samples aren't logged. |
| **Dashboard exposure** | The EKS API endpoint and the dashboard's network load balancer accept traffic only from `dashboard_allowed_cidrs`; `0.0.0.0/0` is rejected by validation. Nodes run in private subnets. Pods run as non-root with a read-only root filesystem, all capabilities dropped and the `restricted` Pod Security Standard. ECR images are immutable and scanned on push. Images are built in CodeBuild from ECR Public base images, inside the VPC. The deploy job reaches the Kubernetes API only through the private endpoint, and its role is the only one with cluster-admin access besides the cluster creator. |
| **Uploads** | The browser never touches S3. The API validates each file with the same rules as the intake Lambda, writes only to `landing/` (100 MB cap), and the Lambda re-validates before anything reaches the raw extracts. File names are sanitised; table names come from a fixed list. The intake role can read and delete only `landing/` and write only `entity=UPLOADS/` and `rejected/`. The dashboard role can start and list executions of this one state machine. |
| **Data agent** | It runs only read-only `SELECT`/`WITH` statements, one per call, and rejects DDL/DML keywords. Its IAM role can't write data anyway. Questions are rate-limited per hour. The Athena per-query scan limit caps cost. |
| **Cost and abuse guard rails** | Athena per-query scan limit, Glue and CodeBuild timeouts and worker caps, schedule off by default, one concurrent Glue run, EKS and QuickSight off by default |
| **Input safety** | The DQ Lambda validates table and database identifiers before building SQL. The dashboard API uses fixed query templates and accepts only entity codes and quarters that match strict patterns. |

## 4. Known gaps and recommendations for production
- Restrict access to the state bucket to the deploy role only.
- Add **CloudTrail data events** on the data buckets for API-level auditing beyond S3 access logs.
- Enable **Glue Data Catalog encryption**. It is account-wide, so it is left out here to avoid affecting other workloads.
- Run the Lambdas inside a **VPC** with VPC endpoints if network egress controls are required.
- Put the dashboard behind **HTTPS and authentication** (an ALB with ACM and Cognito or your IdP) before exposing it beyond a fixed IP allowlist.
- Turn on **EKS control plane logging** and **GuardDuty EKS protection** for production clusters.
- Set `force_destroy_buckets = false` and use a 30-day secret recovery window in production. With `environment = "prod"`, the recovery window is set to 30 days automatically.
- Deploy from CI using **GitHub OIDC with an IAM role** instead of stored access keys.

## Reporting
Please report suspected vulnerabilities privately to the repository owner. Do not open a public issue.
