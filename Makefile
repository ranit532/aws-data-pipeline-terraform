# Credentials come from your environment (AWS_PROFILE or AWS_* env vars) or a
# local, git-ignored .env file. Nothing secret is stored in this repository.
ifneq (,$(wildcard .env))
include .env
export
endif

TF    := terraform -chdir=terraform
PY    ?= python3

.PHONY: help whoami init fmt validate plan apply destroy outputs seed run gold \
        dbt-env dbt-build agent-env agent-check api-key dashboard-local dashboard-deploy \
        start pause status up down

help:
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk -F':.*?## ' '{printf "  %-17s %s\n", $$1, $$2}'

whoami: ## Show which AWS account/identity Terraform will use
	aws sts get-caller-identity --query '{Account:Account,Arn:Arn}' --output table

state-bucket: ## one-time: create the hardened Terraform state bucket and terraform/backend.hcl
	scripts/bootstrap_state_bucket.sh

init: ## terraform init against the remote S3 state (run make state-bucket first)
	@test -f terraform/backend.hcl || { echo 'terraform/backend.hcl missing: run make state-bucket'; exit 1; }
	$(TF) init -backend-config=backend.hcl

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

seed: ## generate the synthetic backfill in AWS CodeBuild straight into Bronze (SCALE=0.05 for a quick test)
	scripts/seed_data.sh $(SCALE)

run: ## run the Step Functions pipeline once and wait
	scripts/run_pipeline.sh

gold: ## rebuild + test the Gold layer only (dbt in AWS CodeBuild)
	scripts/codebuild_run.sh $$($(TF) output -raw dbt_codebuild_project)

dbt-env: ## print exports for running dbt locally against Athena
	@$(TF) output -json dbt_env | $(PY) -c 'import json,sys; [print(f"export {k}={v}") for k,v in json.load(sys.stdin).items()]'

dbt-build: ## optional: run dbt from this machine (first: eval "$$(make -s dbt-env)")
	cd dbt && dbt build --profiles-dir .

agent-env: ## print exports for the data agent and the dashboard API
	@echo "export ATHENA_WORKGROUP=$$($(TF) output -raw athena_workgroup)"
	@$(TF) output -json glue_databases | $(PY) -c 'import json,sys; d=json.load(sys.stdin); print("export SILVER_DATABASE=" + d["silver"]); print("export GOLD_DATABASE=" + d["gold"])'

agent-check: ## print the ground-truth answers (ARGS=--agent also scores the agent)
	$(PY) agent/check_answers.py $(ARGS)

api-key: ## store the Anthropic API key in Secrets Manager (hidden prompt)
	scripts/set_anthropic_api_key.sh

dashboard-local: ## run the dashboard on this machine against the deployed AWS pipeline (http://127.0.0.1:5173)
	scripts/dashboard_local.sh

dashboard-deploy: ## build the image and deploy to EKS, all in AWS CodeBuild (needs enable_dashboard = true)
	scripts/deploy_dashboard.sh

start: ## start the platform: pipeline triggers on, EKS dashboard up, prints the URL (~20-25 min)
	scripts/start.sh

pause: ## pause everything that costs money: running work, triggers, EKS stack; data is kept (~15 min)
	scripts/pause.sh

up: start
down: pause

status: ## what is on (triggers, runs, EKS), the dashboard URL and the hourly cost
	scripts/platform.sh status
