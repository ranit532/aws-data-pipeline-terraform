"""
data_agent.py - an actuarial data agent on Amazon Athena

WHAT IT DOES
  You ask a question in plain English ("What was group PBT in 2025?"). The agent
  answers it the way an analyst would: it looks at the tables, writes SQL, runs it
  on Athena, checks the result and fixes its SQL if something looks wrong.

HOW IT WORKS
  1. Claude gets the question plus the tools it may use.
  2. Claude replies with either a tool request (e.g. run_sql) or the final answer.
  3. For a tool request, THIS code runs the tool on Athena and sends back the result.
  4. Repeat until Claude gives the final answer.
  Claude never touches AWS itself: it can only ask, and this code decides what runs.

TWO MODES (the point of the demo)
  default    Only the Silver tables, as they come from the source systems. No
             documentation, so the agent must guess the business rules (and often
             gets IFRS 17 / Solvency II subtleties wrong).
  --context  The Gold marts built by dbt plus the data team's business definitions
             (dbt schema.yml + semantic_models.yml). Same agent, right answers.

RUN IT
  ant auth login        # or set ANTHROPIC_API_KEY
  export AWS_PROFILE=... ATHENA_WORKGROUP=... SILVER_DATABASE=... GOLD_DATABASE=...
  python agent/data_agent.py "What is UKG's Solvency II ratio at 2026Q3?"
  python agent/data_agent.py "What is UKG's Solvency II ratio at 2026Q3?" --context

  `make agent-env` prints the right exports from the Terraform outputs.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable

import boto3
from anthropic import Anthropic

MODEL = os.environ.get("DATA_AGENT_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("DATA_AGENT_EFFORT", "high")
MAX_TURNS = int(os.environ.get("DATA_AGENT_MAX_TURNS", "25"))
MAX_ROWS = 50
QUERY_TIMEOUT_S = 120

REPO = Path(__file__).resolve().parent.parent
DEFINITIONS_DIR = Path(os.environ.get("DBT_DEFINITIONS_DIR", REPO / "dbt" / "models" / "marts"))

IDENT = re.compile(r"^[a-z0-9_]+(\.[a-z0-9_]+)?$")
FORBIDDEN = re.compile(
    r"\b(insert|update|delete|merge|create|drop|alter|truncate|unload|msck|grant|revoke|call|prepare|execute)\b",
    re.IGNORECASE,
)


class ToolError(Exception):
    """A problem Claude can fix (bad SQL, unknown table); sent back as an error result."""


# ---------------------------------------------------------------------------
# Athena + Glue access (read-only by construction and by IAM)
# ---------------------------------------------------------------------------
class Warehouse:
    def __init__(self, workgroup: str, databases: list[str], region: str | None = None):
        self.workgroup = workgroup
        self.databases = databases
        self.athena = boto3.client("athena", region_name=region)
        self.glue = boto3.client("glue", region_name=region)

    def query(self, sql: str, max_rows: int = MAX_ROWS) -> tuple[list[str], list[list[str]], bool]:
        qid = self.athena.start_query_execution(
            QueryString=sql,
            QueryExecutionContext={"Catalog": "AwsDataCatalog", "Database": self.databases[0]},
            WorkGroup=self.workgroup,
        )["QueryExecutionId"]
        deadline, delay = time.monotonic() + QUERY_TIMEOUT_S, 0.4
        while True:
            status = self.athena.get_query_execution(QueryExecutionId=qid)["QueryExecution"]["Status"]
            state = status["State"]
            if state == "SUCCEEDED":
                break
            if state in ("FAILED", "CANCELLED"):
                raise ToolError(f"Athena query {state.lower()}: {status.get('StateChangeReason', 'no reason given')}")
            if time.monotonic() > deadline:
                self.athena.stop_query_execution(QueryExecutionId=qid)
                raise ToolError(f"Query took longer than {QUERY_TIMEOUT_S}s and was stopped. Aggregate more or filter.")
            time.sleep(delay)
            delay = min(delay * 1.5, 3.0)
        # Athena returns at most 1,000 rows per page; page until max_rows + header + 1 are read.
        columns, rows, token = None, [], None
        while len(rows) < max_rows + 2:
            kw = {"QueryExecutionId": qid, "MaxResults": min(1000, max_rows + 2 - len(rows))}
            if token:
                kw["NextToken"] = token
            page = self.athena.get_query_results(**kw)
            result = page["ResultSet"]
            if columns is None:
                columns = [c["Name"] for c in result["ResultSetMetadata"]["ColumnInfo"]]
            rows += [[d.get("VarCharValue", "NULL") for d in r["Data"]] for r in result["Rows"]]
            token = page.get("NextToken")
            if not token:
                break
        if rows and rows[0] == columns:  # SELECT results repeat the header as the first row
            rows = rows[1:]
        return columns, rows[:max_rows], len(rows) > max_rows

    def tables(self) -> list[tuple[str, str, str]]:
        out = []
        for db in self.databases:
            for page in self.glue.get_paginator("get_tables").paginate(DatabaseName=db):
                for t in page["TableList"]:
                    if not t["Name"].startswith("metricflow"):
                        out.append((db, t["Name"], t.get("Description", "")))
        return out

    def columns(self, database: str, table: str) -> list[tuple[str, str]]:
        try:
            t = self.glue.get_table(DatabaseName=database, Name=table)["Table"]
        except self.glue.exceptions.EntityNotFoundException:
            raise ToolError(f"Table {database}.{table} does not exist. Use list_tables.") from None
        cols = t.get("StorageDescriptor", {}).get("Columns", []) + t.get("PartitionKeys", [])
        return [(c["Name"], c["Type"]) for c in cols]


def as_text(columns, rows, truncated=False) -> str:
    lines = [" | ".join(columns)] + [" | ".join(r) for r in rows]
    if truncated:
        lines.append(f"... (only the first {len(rows)} rows shown; aggregate or filter to see the rest)")
    return "\n".join(lines) if rows else " | ".join(columns) + "\n(no rows)"


# ---------------------------------------------------------------------------
# The agent
# ---------------------------------------------------------------------------
@dataclass
class Step:
    tool: str
    input: dict
    output: str
    is_error: bool = False


@dataclass
class AgentResult:
    answer: str
    sql: str | None
    steps: list[Step] = field(default_factory=list)
    stop_reason: str = ""
    turns: int = 0


class DataAgent:
    def __init__(self, use_context: bool, workgroup: str, silver_db: str, gold_db: str | None,
                 region: str | None = None, client: Anthropic | None = None, today: date | None = None):
        if use_context and not gold_db:
            raise ValueError("--context needs GOLD_DATABASE")
        self.use_context = use_context
        dbs = [gold_db, silver_db] if use_context else [silver_db]
        self.wh = Warehouse(workgroup, dbs, region)
        self.client = client or Anthropic()
        self.today = today or date.today()

        self.tools: dict[str, Callable[..., str]] = {
            "list_tables": self.list_tables,
            "describe_table": self.describe_table,
            "run_sql": self.run_sql,
        }
        self.tool_specs = [
            spec("list_tables", "List every table the agent can query, with its database."),
            spec("describe_table", "Show the columns, types and 3 sample rows of one table. "
                 "Pass the table as database.table.", {"table": "database.table"}),
            spec("run_sql", f"Run ONE read-only Athena (Trino SQL) SELECT query and get up to {MAX_ROWS} rows. "
                 "Always qualify tables as database.table.", {"sql": "The SELECT or WITH query"}),
        ]
        if use_context:
            self.tools["get_business_definitions"] = self.get_business_definitions
            self.tool_specs.append(spec(
                "get_business_definitions",
                "Read the data team's documented Gold models and metric definitions (dbt). "
                "Read this before computing any business metric."))

    # ---- tools ------------------------------------------------------------
    def list_tables(self) -> str:
        rows = [[db, name, desc[:120]] for db, name, desc in self.wh.tables()]
        return as_text(["database", "table", "description"], rows)

    def describe_table(self, table: str) -> str:
        table = table.strip().strip('"').lower()
        if not IDENT.match(table):
            raise ToolError("Pass a plain table name as database.table")
        db, _, name = table.rpartition(".")
        db = db or self.wh.databases[0]
        if db not in self.wh.databases:
            raise ToolError(f"Database {db} is not available. Available: {', '.join(self.wh.databases)}")
        cols = self.wh.columns(db, name)
        sample = as_text(*self.wh.query(f'SELECT * FROM "{db}"."{name}" LIMIT 3', 3))
        return as_text(["column", "type"], [list(c) for c in cols]) + "\n\nSample rows:\n" + sample

    def run_sql(self, sql: str) -> str:
        cleaned = re.sub(r"--[^\n]*|/\*.*?\*/", " ", sql, flags=re.S).strip().rstrip(";").strip()
        if ";" in cleaned:
            raise ToolError("Run one statement at a time.")
        if not re.match(r"^(select|with)\b", cleaned, re.IGNORECASE) or FORBIDDEN.search(cleaned):
            raise ToolError("Only read-only SELECT / WITH queries are allowed.")
        return as_text(*self.wh.query(cleaned))

    def get_business_definitions(self) -> str:
        files = ["schema.yml", "semantic_models.yml"]
        return "\n\n".join(f"# {f}\n" + (DEFINITIONS_DIR / f).read_text() for f in files)

    # ---- prompt -----------------------------------------------------------
    def system_prompt(self) -> str:
        dbs = ", ".join(self.wh.databases)
        text = (
            "You are a data analyst agent for Meridian, an insurance group with five legal entities in the UK, "
            "Ireland, Germany and France that reports under IFRS 17 and Solvency II. "
            f"Today is {self.today.isoformat()}. You can query these Athena databases: {dbs}.\n"
            "You learn about the data only through your tools. Work like an analyst: find the tables you need, "
            "look at their columns and sample rows, write SQL (Athena uses the Trino dialect), run it, and check "
            "that the result makes sense before answering. If it doesn't, fix the SQL and run it again.\n"
            "Final answer: the number(s) with currency and units, one or two lines on how you got them, any "
            "assumption you had to make, and the final SQL in a ```sql code block."
        )
        if self.use_context:
            text += (
                "\nThe data team documents the Gold marts and the metric definitions in dbt. Read the business "
                "definitions first, prefer the documented Gold tables over the Silver ones, and follow the "
                "definitions exactly."
            )
        return text

    # ---- loop -------------------------------------------------------------
    def ask(self, question: str, on_step: Callable[[Step], None] | None = None) -> AgentResult:
        messages: list[dict] = [{"role": "user", "content": question}]
        steps: list[Step] = []
        system = self.system_prompt()

        for turn in range(1, MAX_TURNS + 1):
            response = self.client.beta.messages.create(
                model=MODEL,
                max_tokens=16000,
                # If a safety classifier declines, the API retries on a fallback model.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                thinking={"type": "adaptive"},
                output_config={"effort": EFFORT},
                system=system,
                tools=self.tool_specs,
                messages=messages,
            )
            # Keep the full content (thinking blocks included) so the next turn stays valid.
            # After a pause_turn the reply continues the same assistant turn.
            if messages[-1]["role"] == "assistant":
                messages[-1]["content"] = list(messages[-1]["content"]) + list(response.content)
            else:
                messages.append({"role": "assistant", "content": response.content})

            if response.stop_reason == "refusal":
                return AgentResult("The model declined to answer this question.", None, steps, "refusal", turn)
            if response.stop_reason == "pause_turn":
                continue
            if response.stop_reason != "tool_use":
                answer = final_text(response.content)
                return AgentResult(answer, last_sql(answer), steps, response.stop_reason, turn)

            results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                step = self._run_tool(block.name, block.input or {})
                steps.append(step)
                if on_step:
                    on_step(step)
                results.append({"type": "tool_result", "tool_use_id": block.id,
                                "content": step.output, "is_error": step.is_error})
            messages.append({"role": "user", "content": results})

        return AgentResult(f"Stopped after {MAX_TURNS} turns without a final answer.", None, steps,
                           "max_turns", MAX_TURNS)

    def _run_tool(self, name: str, args: dict) -> Step:
        fn = self.tools.get(name)
        if fn is None:
            return Step(name, args, f"Unknown tool {name}", True)
        try:
            return Step(name, args, fn(**args))
        except ToolError as exc:
            return Step(name, args, str(exc), True)
        except TypeError as exc:
            return Step(name, args, f"Bad arguments: {exc}", True)
        except Exception as exc:  # noqa: BLE001 - AWS errors go back to Claude as text
            return Step(name, args, f"{type(exc).__name__}: {exc}", True)


def spec(name: str, description: str, inputs: dict[str, str] | None = None) -> dict:
    props = {k: {"type": "string", "description": v} for k, v in (inputs or {}).items()}
    return {"name": name, "description": description,
            "input_schema": {"type": "object", "properties": props, "required": list(props)}}


def final_text(content) -> str:
    return "\n".join(b.text for b in content if getattr(b, "type", "") == "text").strip()


def last_sql(answer: str) -> str | None:
    blocks = re.findall(r"```sql\s*(.*?)```", answer, flags=re.S | re.IGNORECASE)
    return blocks[-1].strip() if blocks else None


def from_env(use_context: bool, **kwargs) -> DataAgent:
    missing = [v for v in ("ATHENA_WORKGROUP", "SILVER_DATABASE") if not os.environ.get(v)]
    if use_context and not os.environ.get("GOLD_DATABASE"):
        missing.append("GOLD_DATABASE")
    if missing:
        raise SystemExit(f"Set {', '.join(missing)} (run `make agent-env` for the values).")
    return DataAgent(use_context, os.environ["ATHENA_WORKGROUP"], os.environ["SILVER_DATABASE"],
                     os.environ.get("GOLD_DATABASE"), os.environ.get("AWS_REGION"), **kwargs)


def main() -> None:
    parser = argparse.ArgumentParser(description="Ask the actuarial data platform a question.")
    parser.add_argument("question")
    parser.add_argument("--context", action="store_true", help="use the dbt Gold marts and business definitions")
    args = parser.parse_args()

    agent = from_env(args.context)
    mode = "Gold marts + dbt definitions" if args.context else "Silver tables only (no definitions)"
    print(f"\nQ: {args.question}\n   [{mode}, model {MODEL}]\n")

    def show(step: Step) -> None:
        arg = next(iter(step.input.values()), "") if step.input else ""
        arg = " ".join(str(arg).split())
        print(f"-> {step.tool}({arg[:110]}{'...' if len(arg) > 110 else ''})" + ("  [error]" if step.is_error else ""))
        preview = step.output.splitlines()[:4]
        for line in preview:
            print(f"     {line[:120]}")

    result = agent.ask(args.question, on_step=show)
    print(f"\n{result.answer}\n\n({len(result.steps)} tool calls, {result.turns} turns, stop: {result.stop_reason})")
    sys.exit(0 if result.stop_reason == "end_turn" else 1)


if __name__ == "__main__":
    main()
