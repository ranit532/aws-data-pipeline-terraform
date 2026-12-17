# Dashboard image: React build served by the FastAPI backend, which also runs
# the data agent. Build context is the repository root.
#   Built in AWS CodeBuild (dashboard/buildspec.yml); base images come from ECR Public.

# ---- 1. React build -------------------------------------------------------
FROM public.ecr.aws/docker/library/node:22-alpine AS web
WORKDIR /web
COPY dashboard/frontend/package.json dashboard/frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY dashboard/frontend/ ./
RUN npm run build

# ---- 2. API + static files ------------------------------------------------
FROM public.ecr.aws/docker/library/python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    STATIC_DIR=/app/backend/static \
    DBT_DEFINITIONS_DIR=/app/definitions
WORKDIR /app
COPY dashboard/backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt
COPY agent/data_agent.py agent/data_agent.py
# The agent's business definitions are the dbt docs, shipped with the image.
COPY dbt/models/marts/schema.yml dbt/models/marts/semantic_models.yml definitions/
COPY dashboard/backend/app.py dashboard/backend/ops.py backend/
# Upload rules shared with the upload intake Lambda
COPY src/lambdas/upload_intake/lambda_function.py upload_intake/lambda_function.py
COPY --from=web /web/dist backend/static

RUN useradd --uid 10001 --no-create-home app
USER 10001
WORKDIR /app/backend
EXPOSE 8080
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--no-server-header"]
