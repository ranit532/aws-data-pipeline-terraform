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

  # Remote state (recommended for anything beyond a personal sandbox).
  # Local state is used by default. To switch to S3 with native locking:
  #   1. cp backend.hcl.example backend.hcl   (git-ignored) and fill it in
  #   2. uncomment the line below
  #   3. terraform init -backend-config=backend.hcl -migrate-state
  #
  # backend "s3" {}
}
