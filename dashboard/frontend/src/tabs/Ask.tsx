import { useState } from "react";
import { postJson, type Meta } from "../api";

interface Step { tool: string; input: Record<string, unknown>; output: string; is_error: boolean }
interface Answer { answer: string; sql: string | null; stop_reason: string; steps: Step[] }

const EXAMPLES = [
  "What was the group's profit before tax in 2025, in GBP?",
  "What is UKG's Solvency II ratio at 2026Q3?",
  "What drove the change in IEL's solvency ratio in 2025Q2?",
  "Which products had claims worse than expected in 2025?",
];

export default function Ask({ meta }: { meta: Meta }) {
  const [question, setQuestion] = useState(EXAMPLES[0]);
  const [useContext, setUseContext] = useState(true);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Answer | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit() {
    setBusy(true); setError(null); setResult(null);
    try {
      setResult(await postJson<Answer>("/api/agent/ask", { question, use_context: useContext }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (!meta.agent_enabled) {
    return <section className="card"><h2>Ask the data</h2>
      <p className="muted">The data agent is not configured. Store an Anthropic API key with
        scripts/set_anthropic_api_key.sh and redeploy.</p></section>;
  }
  return (
    <div className="grid ask">
      <section className="card">
        <h2>Ask the data</h2>
        <p className="desc">A Claude agent answers in plain English by writing and running SQL on Athena. With the
          business definitions it uses the documented Gold marts; without them it only sees the Silver tables and has
          to guess the IFRS 17 and Solvency II rules.</p>
        <textarea value={question} onChange={(e) => setQuestion(e.target.value)} maxLength={500} />
        <div className="filters" style={{ marginTop: 8 }}>
          <label><input type="checkbox" checked={useContext} onChange={(e) => setUseContext(e.target.checked)} />
            Use the dbt business definitions</label>
          <button className="primary" onClick={submit} disabled={busy || question.trim().length < 5}>
            {busy ? "Thinking…" : "Ask"}</button>
        </div>
        <p className="muted" style={{ fontSize: 12.5 }}>Try: {EXAMPLES.slice(1).map((q) => (
          <button key={q} className="toggle" style={{ margin: "2px 4px 2px 0" }} onClick={() => setQuestion(q)}>{q}</button>))}</p>
      </section>
      <section className="card">
        <h2>Answer {result && <span className="badge">{result.steps.length} tool calls</span>}</h2>
        {error && <p className="error">{error}</p>}
        {busy && <p className="muted">The agent is exploring the tables and running SQL. This can take a minute.</p>}
        {result && (
          <>
            <div className="answer">{result.answer.replace(/```sql[\s\S]*?```/g, "").trim()}</div>
            {result.sql && <><h2 style={{ marginTop: 12 }}>Final SQL</h2><pre>{result.sql}</pre></>}
            <h2 style={{ marginTop: 12 }}>How it got there</h2>
            {result.steps.map((s, i) => (
              <details key={i}>
                <summary>{i + 1}. {s.tool}{s.is_error ? " (error)" : ""} {String(Object.values(s.input)[0] ?? "").slice(0, 80)}</summary>
                <pre>{String(Object.values(s.input)[0] ?? "")}{"\n\n"}{s.output}</pre>
              </details>
            ))}
          </>
        )}
        {!result && !busy && !error && <p className="muted">The answer, the SQL behind it and every step appear here.</p>}
      </section>
    </div>
  );
}
