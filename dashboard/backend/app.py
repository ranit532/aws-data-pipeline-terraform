"""
Dashboard API for the Actuarial Data Platform.

Serves the React build and a small JSON API over the Gold marts in Athena.
Every query is a fixed template; the only user inputs (entity code, quarter)
are validated against strict patterns before they reach SQL. Results are cached
in memory for CACHE_TTL_SECONDS, because Gold changes only when the pipeline runs.

Environment
  ATHENA_WORKGROUP, GOLD_DATABASE, SILVER_DATABASE, AWS_REGION
  ANTHROPIC_SECRET_ID   Secrets Manager id of the Anthropic API key (data agent)
  BRONZE_BUCKET, STATE_MACHINE_ARN, MAX_UPLOAD_MB   uploads and pipeline runs (ops.py)
  STATIC_DIR            React build to serve (default ./static)
"""
from __future__ import annotations

import os
import re
import sys
import threading
import time
from collections import deque
from pathlib import Path

import boto3
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "agent"))
sys.path.insert(0, "/app/agent")
from data_agent import DataAgent, Warehouse  # noqa: E402
import ops  # noqa: E402

WORKGROUP = os.environ.get("ATHENA_WORKGROUP", "")
GOLD = os.environ.get("GOLD_DATABASE", "")
SILVER = os.environ.get("SILVER_DATABASE", "")
REGION = os.environ.get("AWS_REGION")
SECRET_ID = os.environ.get("ANTHROPIC_SECRET_ID", "")
STATIC_DIR = Path(os.environ.get("STATIC_DIR", Path(__file__).parent / "static"))
CACHE_TTL = int(os.environ.get("CACHE_TTL_SECONDS", "600"))
AGENT_LIMIT_PER_HOUR = int(os.environ.get("AGENT_LIMIT_PER_HOUR", "30"))

ENTITY = re.compile(r"^[A-Z]{3}$")
QUARTER = re.compile(r"^\d{4}Q[1-4]$")
DB = re.compile(r"^[a-z0-9_]+$")

app = FastAPI(title="Actuarial Data Platform API", docs_url="/api/docs", openapi_url="/api/openapi.json")
_wh: Warehouse | None = None
_cache: dict[str, tuple[float, list[dict]]] = {}
_lock = threading.Lock()


def wh() -> Warehouse:
    global _wh
    if _wh is None:
        if not (WORKGROUP and DB.match(GOLD)):
            raise HTTPException(503, "ATHENA_WORKGROUP / GOLD_DATABASE not configured")
        _wh = Warehouse(WORKGROUP, [GOLD, SILVER] if SILVER else [GOLD], REGION)
    return _wh


def num(v: str):
    if v in ("NULL", ""):
        return None
    try:
        f = float(v)
    except ValueError:
        return v
    return int(f) if f.is_integer() and "." not in v and "e" not in v.lower() else f


def query(sql: str) -> list[dict]:
    """Run a fixed query template on Gold and return rows as dicts (cached)."""
    sql = sql.replace("{gold}", f'"{GOLD}"')
    with _lock:
        hit = _cache.get(sql)
        if hit and time.time() - hit[0] < CACHE_TTL:
            return hit[1]
    cols, rows, _ = wh().query(sql, max_rows=2000)
    out = [{c: num(v) for c, v in zip(cols, r)} for r in rows]
    with _lock:
        _cache[sql] = (time.time(), out)
    return out


def check(value: str | None, pattern: re.Pattern, name: str) -> str | None:
    if value is not None and not pattern.match(value):
        raise HTTPException(400, f"invalid {name}")
    return value


def latest_quarter() -> str:
    return query("SELECT MAX(reporting_quarter) AS q FROM {gold}.fct_solvency_position")[0]["q"]


# ---------------------------------------------------------------------------
@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/meta")
def meta():
    entities = query("SELECT entity_code, entity_name, local_currency, country FROM {gold}.dim_entity ORDER BY entity_code")
    quarters = [r["reporting_quarter"] for r in
                query("SELECT reporting_quarter FROM {gold}.dim_quarter WHERE has_valuation_results ORDER BY reporting_quarter")]
    return {"entities": entities, "quarters": quarters, "latest_quarter": quarters[-1] if quarters else None,
            "agent_enabled": bool(SECRET_ID)}


@app.get("/api/overview")
def overview():
    q = latest_quarter()
    year = q[:4]
    pbt = query(f"""
        SELECT reporting_quarter, SUM(profit_before_tax_gbp) AS pbt_gbp, SUM(insurance_revenue_gbp) AS revenue_gbp
        FROM {{gold}}.fct_profit_before_tax GROUP BY 1 ORDER BY 1""")
    sol = query(f"""
        SELECT SUM(eligible_own_funds_gbp) / SUM(scr_gbp) AS group_ratio,
               SUM(eligible_own_funds_gbp) AS eligible_own_funds_gbp, SUM(scr_gbp) AS scr_gbp
        FROM {{gold}}.fct_solvency_position WHERE reporting_quarter = '{q}'""")[0]
    csm = query(f"""SELECT SUM(csm_closing_gbp) AS csm_gbp, SUM(csm_release_gbp) AS release_gbp
        FROM {{gold}}.fct_ifrs17_csm_rollforward WHERE reporting_quarter = '{q}'""")[0]
    ae = query(f"""SELECT SUM(actual_claims_gbp) / NULLIF(SUM(expected_claims_gbp), 0) AS claims_ae
        FROM {{gold}}.fct_actual_vs_expected WHERE reporting_quarter LIKE '{year}%'""")[0]
    ytd = sum(r["pbt_gbp"] or 0 for r in pbt if r["reporting_quarter"].startswith(year))
    return {"quarter": q, "year": year, "pbt_ytd_gbp": ytd, "pbt_by_quarter": pbt, "solvency": sol,
            "csm": csm, "claims_ae_ytd": ae["claims_ae"]}


@app.get("/api/pbt")
def pbt(entity: str | None = None):
    check(entity, ENTITY, "entity")
    where = f"WHERE entity_code = '{entity}'" if entity else ""
    return query(f"""
        SELECT reporting_quarter, entity_code,
               insurance_service_result_gbp, net_reinsurance_result_gbp, net_investment_result_gbp,
               other_income_gbp, -non_attributable_expenses_gbp AS overheads_gbp, profit_before_tax_gbp
        FROM {{gold}}.fct_profit_before_tax {where} ORDER BY reporting_quarter, entity_code""")


@app.get("/api/csm")
def csm(quarter: str | None = None):
    q = check(quarter, QUARTER, "quarter") or latest_quarter()
    walk = query(f"""
        SELECT entity_code, SUM(csm_opening_gbp) AS opening, SUM(csm_new_business_gbp) AS new_business,
               SUM(csm_interest_accretion_gbp) AS interest_accretion,
               SUM(csm_changes_in_estimates_gbp) AS changes_in_estimates,
               -SUM(csm_release_gbp) AS release, SUM(csm_closing_gbp) AS closing
        FROM {{gold}}.fct_ifrs17_csm_rollforward WHERE reporting_quarter = '{q}'
        GROUP BY 1 ORDER BY 1""")
    trend = query("""
        SELECT reporting_quarter, entity_code, SUM(csm_closing_gbp) AS csm_closing_gbp,
               SUM(lc_closing_gbp) AS loss_component_gbp
        FROM {gold}.fct_ifrs17_csm_rollforward GROUP BY 1, 2 ORDER BY 1, 2""")
    by_model = query(f"""
        SELECT measurement_model, profitability_group, SUM(csm_closing_gbp) AS csm_closing_gbp
        FROM {{gold}}.fct_ifrs17_csm_rollforward WHERE reporting_quarter = '{q}' GROUP BY 1, 2 ORDER BY 1, 2""")
    return {"quarter": q, "walk": walk, "trend": trend, "by_model": by_model}


@app.get("/api/solvency")
def solvency():
    return query("""
        SELECT reporting_quarter, entity_code, solvency_ratio, solvency_ratio_before_tiering, mcr_coverage_ratio,
               eligible_own_funds_gbp, total_own_funds_gbp, scr_gbp, mcr_gbp,
               tier1_unrestricted * fx_closing_rate AS tier1_unrestricted_gbp,
               tier1_restricted_eligible * fx_closing_rate AS tier1_restricted_gbp,
               tier2_and_3_eligible * fx_closing_rate AS tier2_and_3_gbp
        FROM {gold}.fct_solvency_position ORDER BY reporting_quarter, entity_code""")


@app.get("/api/solvency-drivers")
def solvency_drivers(entity: str, quarter: str | None = None):
    check(entity, ENTITY, "entity")
    q = check(quarter, QUARTER, "quarter") or latest_quarter()
    rows = query(f"""
        SELECT driver, driver_group, ratio_impact, opening_solvency_ratio, closing_solvency_ratio
        FROM {{gold}}.fct_solvency_ratio_drivers
        WHERE entity_code = '{entity}' AND reporting_quarter = '{q}'
        ORDER BY ABS(ratio_impact) DESC""")
    scr = query(f"""
        SELECT module, SUM(amount_gbp) AS amount_gbp FROM {{gold}}.fct_scr_breakdown
        WHERE entity_code = '{entity}' AND reporting_quarter = '{q}' GROUP BY 1 ORDER BY 2 DESC""")
    return {"entity": entity, "quarter": q, "drivers": rows, "scr_modules": scr}


@app.get("/api/ave")
def ave(quarter: str | None = None):
    q = check(quarter, QUARTER, "quarter") or latest_quarter()
    year = q[:4]
    by_product = query(f"""
        SELECT product_code, SUM(expected_claims_gbp) AS expected_claims_gbp, SUM(actual_claims_gbp) AS actual_claims_gbp,
               SUM(actual_claims_gbp) / NULLIF(SUM(expected_claims_gbp), 0) AS ae_ratio,
               SUM(expense_variance_gbp) AS expense_variance_gbp
        FROM {{gold}}.fct_actual_vs_expected WHERE reporting_quarter LIKE '{year}%'
        GROUP BY 1 HAVING SUM(expected_claims_gbp) > 0 ORDER BY 1""")
    trend = query("""
        SELECT reporting_quarter, entity_code,
               SUM(actual_claims_gbp) / NULLIF(SUM(expected_claims_gbp), 0) AS ae_ratio
        FROM {gold}.fct_actual_vs_expected GROUP BY 1, 2 ORDER BY 1, 2""")
    return {"year": year, "by_product": by_product, "trend": trend}


# ---------------------------------------------------------------------------
# Ask the data (data agent). Rate-limited; the key comes from Secrets Manager.
# ---------------------------------------------------------------------------
class Ask(BaseModel):
    question: str = Field(min_length=5, max_length=500)
    use_context: bool = True


_calls: deque[float] = deque()
_agent_key: str | None = None


def anthropic_key() -> str:
    global _agent_key
    if _agent_key is None:
        if not SECRET_ID:
            raise HTTPException(503, "The data agent is not configured (no ANTHROPIC_SECRET_ID).")
        sm = boto3.client("secretsmanager", region_name=REGION)
        try:
            _agent_key = sm.get_secret_value(SecretId=SECRET_ID)["SecretString"].strip()
        except sm.exceptions.ResourceNotFoundException:
            raise HTTPException(503, "No Anthropic API key stored yet (run scripts/set_anthropic_api_key.sh).")
    return _agent_key


@app.post("/api/agent/ask")
def ask(body: Ask, request: Request):
    now = time.time()
    with _lock:
        while _calls and now - _calls[0] > 3600:
            _calls.popleft()
        if len(_calls) >= AGENT_LIMIT_PER_HOUR:
            raise HTTPException(429, "The agent's hourly question limit is reached. Try again later.")
        _calls.append(now)
    from anthropic import Anthropic

    agent = DataAgent(body.use_context, WORKGROUP, SILVER, GOLD, REGION, client=Anthropic(api_key=anthropic_key()))
    result = agent.ask(body.question)
    return {
        "answer": result.answer,
        "sql": result.sql,
        "stop_reason": result.stop_reason,
        "steps": [{"tool": s.tool, "input": s.input, "output": s.output[:2000], "is_error": s.is_error}
                  for s in result.steps],
    }


# ---------------------------------------------------------------------------
# Operations: uploads, pipeline runs, reconciliation (see ops.py)
# ---------------------------------------------------------------------------
app.include_router(ops.router)


@app.get("/api/reconciliation")
def reconciliation():
    if not DB.match(SILVER):
        raise HTTPException(503, "SILVER_DATABASE not configured")

    def silver(sql: str) -> list[dict]:
        cols, rows, _ = wh().query(sql, max_rows=100)
        return [{c: num(v) for c, v in zip(cols, r)} for r in rows]

    return ops.reconciliation(silver, SILVER)


# ---------------------------------------------------------------------------
# React build (single-page app)
# ---------------------------------------------------------------------------
if (STATIC_DIR / "assets").exists():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    index = STATIC_DIR / "index.html"
    if path.startswith("api/") or not index.exists():
        raise HTTPException(404)
    # Top-level static files (favicon); only plain names, no path traversal.
    if re.fullmatch(r"[A-Za-z0-9_-]+\.(svg|png|ico|txt)", path) and (STATIC_DIR / path).is_file():
        return FileResponse(STATIC_DIR / path)
    return FileResponse(index)
