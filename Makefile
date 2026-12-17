# Credentials come from your environment (AWS_PROFILE or AWS_* env vars) or a
# local, git-ignored .env file. Nothing secret is stored in this repository.
ifneq (,$(wildcard .env))
include .env
export
endif

TF    := terraform -chdir=terraform
SCALE ?= 1.0
PY    ?= python3

.PHONY: help whoami init fmt validate plan apply destroy outputs data upload run \
        dbt-env dbt-build agent-env agent-check api-key dashboard-dev dashboard-deploy

help:
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk -F':.*?## ' '{printf "  %-17s %s\n", $$1, $$2}'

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

data: ## generate the synthetic insurance backfill into ./data/insurance (SCALE=1.0 is ~13M rows)
	$(PY) scripts/generate_insurance_data.py --out data/insurance --scale $(SCALE)

upload: ## upload ./data/insurance to the Bronze bucket
	scripts/upload_sample_data.sh

run: ## run the Step Functions pipeline once and wait
	scripts/run_pipeline.sh

dbt-env: ## print exports for running dbt locally against Athena
	@$(TF) output -json dbt_env | $(PY) -c 'import json,sys; [print(f"export {k}={v}") for k,v in json.load(sys.stdin).items()]'

dbt-build: ## run dbt build locally (first: eval "$$(make -s dbt-env)")
	cd dbt && dbt build --profiles-dir .

agent-env: ## print exports for the data agent and the dashboard API
	@echo "export ATHENA_WORKGROUP=$$($(TF) output -raw athena_workgroup)"
	@$(TF) output -json glue_databases | $(PY) -c 'import json,sys; d=json.load(sys.stdin); print("export SILVER_DATABASE=" + d["silver"]); print("export GOLD_DATABASE=" + d["gold"])'

agent-check: ## print the ground-truth answers (ARGS=--agent also scores the agent)
	$(PY) agent/check_answers.py $(ARGS)

api-key: ## store the Anthropic API key in Secrets Manager (hidden prompt)
	scripts/set_anthropic_api_key.sh

dashboard-dev: ## how to run the dashboard locally (API on :8000, Vite on :5173)
	@echo 'Terminal 1: eval "$$(make -s agent-env)" && cd dashboard/backend && uvicorn app:app --reload --port 8000'
	@echo 'Terminal 2: cd dashboard/frontend && npm install && npm run dev'

dashboard-deploy: ## build, push and deploy the dashboard to EKS (needs enable_dashboard = true)
	scripts/deploy_dashboard.sh
