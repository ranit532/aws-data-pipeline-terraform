# Credentials come from your environment (AWS_PROFILE or AWS_* env vars) or a
# local, git-ignored .env file. Nothing secret is stored in this repository.
ifneq (,$(wildcard .env))
include .env
export
endif

TF := terraform -chdir=terraform

.PHONY: help whoami init fmt validate plan apply destroy data upload api-key run outputs

help:
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk -F':.*?## ' '{printf "  %-10s %s\n", $$1, $$2}'

whoami: ## Show which AWS account/identity Terraform will use
	aws sts get-caller-identity --query '{Account:Account,Arn:Arn}' --output table

init: ## terraform init
	$(TF) init

fmt: ## terraform fmt
	$(TF) fmt -recursive

validate: ## terraform validate
	$(TF) validate

plan: ## terraform plan -> tfplan
	$(TF) plan -out=tfplan

apply: ## apply the saved plan
	$(TF) apply tfplan

destroy: ## tear everything down
	$(TF) destroy

outputs: ## show Terraform outputs
	$(TF) output

data: ## download Kaggle sample CSV/JSON into ./data (git-ignored)
	scripts/fetch_sample_data.sh

upload: ## upload ./data to the Bronze bucket
	scripts/upload_sample_data.sh

api-key: ## store the YouTube API key in Secrets Manager (hidden prompt)
	scripts/set_youtube_api_key.sh

run: ## run the Step Functions pipeline and wait
	scripts/run_pipeline.sh --crawl
