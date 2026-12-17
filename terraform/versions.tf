terraform {
  required_version = ">= 1.10.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.80"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.6"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # Remote state in S3 (encrypted, versioned, S3-native locking).
  # Settings come from terraform/backend.hcl (git-ignored), written by
  # scripts/bootstrap_state_bucket.sh; `make init` passes it in.
  backend "s3" {}
}
