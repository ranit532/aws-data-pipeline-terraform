# Security

This document is the security assessment for this repository and the infrastructure it deploys.

## 1. Secrets never enter the repository

| Secret | Where it lives | How it stays out of git |
|---|---|---|
| AWS access keys | `~/.aws/credentials`, AWS SSO, shell env vars, or a local `.env` | `.env`, `*.tfvars`, `credentials*` and `.aws/` are git-ignored. `providers.tf` contains no credentials. The provider uses the standard AWS credential chain. |
| YouTube API key | AWS Secrets Manager (encrypted with the pipeline CMK) | Terraform creates only the empty secret. `scripts/set_youtube_api_key.sh` writes the value from a hidden prompt over stdin, so it never appears in files, shell history, the process list, plan output or Terraform state. |
| Alert e-mail (PII) | `terraform/terraform.tfvars` | `*.tfvars` is git-ignored, and the variable is marked `sensitive`. |
| Terraform state | Local file, or optionally a private encrypted S3 bucket | `*.tfstate*` and `.terraform/` are git-ignored. `backend.hcl.example` shows encrypted S3 state with native locking. |
| Datasets | `./data` | Git-ignored and downloaded on demand. |

### Defense in depth against accidental commits
1. **`.gitignore`** covers every file type listed above.
2. **pre-commit hooks** (`pre-commit install`) run before each commit: `gitleaks`, `detect-aws-credentials`, `detect-private-key`, and a check for large files.
3. **CI (`.github/workflows/ci.yml`)** runs `gitleaks` over the full history on every push and pull request, so a leak is caught even if the local hooks were skipped.

**Enable GitHub's own protections too:** Settings → Code security → *Secret scanning* and *Push protection*.

### If a credential is ever exposed
1. **Deactivate or rotate it immediately** (IAM → Users → Security credentials, or regenerate the key in Google Cloud). Removing it from git is not enough, because it stays in history and in forks.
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
| **Encryption at rest** | One customer-managed KMS key with annual rotation for S3 (with bucket keys), SNS, Secrets Manager, CloudWatch Logs, Lambda environment variables and Athena results |
| **Encryption in transit** | Every bucket policy denies requests where `aws:SecureTransport = false` |
| **S3 exposure** | All four Block Public Access settings on, `BucketOwnerEnforced` (no ACLs), versioning on, noncurrent versions expire after 30 days |
| **IAM** | Separate roles for each Lambda, Glue, Step Functions and EventBridge. Policies are scoped to specific buckets, prefixes, catalog databases, functions, jobs, the topic and the key. Trust policies require `aws:SourceAccount` (confused-deputy protection). |
| **Logging** | Lambda and Step Functions logs are KMS-encrypted with fixed retention. Step Functions logs exclude execution data, so data samples aren't logged. |
| **Secrets in logs** | The ingestion Lambda strips `key=` from any error text before logging or alerting. |
| **Cost and abuse guard rails** | Athena per-query scan limit, Glue timeout and worker caps, schedule off by default, one concurrent Glue run per job |
| **Input safety** | The DQ Lambda validates table and database identifiers before building SQL. |

## 4. Known gaps and recommendations for production
- Use **remote state** (S3 with versioning and encryption, `use_lockfile = true`) and restrict access to the state bucket.
- Enable **S3 server access logging** or **CloudTrail data events** on the data buckets.
- Enable **Glue Data Catalog encryption**. It is account-wide, so it is left out here to avoid affecting other workloads.
- Run the Lambdas inside a **VPC** with VPC endpoints if network egress controls are required. The ingestion Lambda needs internet egress to reach the YouTube API.
- Set `force_destroy_buckets = false` and use a 30-day secret recovery window in production. With `environment = "prod"`, the recovery window is set to 30 days automatically.
- Deploy from CI using **GitHub OIDC with an IAM role** instead of stored access keys.

## Reporting
Please report suspected vulnerabilities privately to the repository owner. Do not open a public issue.
