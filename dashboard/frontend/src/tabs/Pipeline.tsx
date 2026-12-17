import { useState } from "react";
import { postJson } from "../api";
import { Kpi, Loading } from "../components/ChartCard";
import { Status } from "../components/Status";
import { duration, when } from "../format";
import { usePoll } from "../usePoll";

interface Run { name: string; status: string; trigger: string; started: string | null; stopped: string | null; error: string | null }
interface Recon {
  table: string; bronze_files: number; bronze_mb: number; upload_files: number; silver_rows: number | null;
  silver_keys: number | null; silver_from_uploads: number | null; silver_processed_at: string | null; unique_keys: boolean;
}

const STEPS = ["Trigger", "Bronze (raw)", "Silver (Glue)", "Data quality gate", "Gold (dbt on Athena)", "Dashboards"];

export default function Pipeline() {
  const { data: runs, error: runsError, reload } = usePoll<Run[]>("/api/pipeline/runs", 10000);
  const { data: recon, error: reconError } = usePoll<Recon[]>("/api/reconciliation", 60000);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const running = runs?.some((r) => r.status === "RUNNING");
  const lastOk = runs?.find((r) => r.status === "SUCCEEDED");
  const failed = runs?.filter((r) => r.status === "FAILED" || r.status === "TIMED_OUT").length ?? 0;

  const runNow = async () => {
    setBusy(true);
    try {
      await postJson("/api/pipeline/run", {});
      setMsg({ ok: true, text: "Pipeline started." });
      reload();
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <ol className="flow" aria-label="Pipeline stages">
        {STEPS.map((s, i) => <li key={s}><span className="n">{i + 1}</span>{s}</li>)}
      </ol>
      <div className="kpis">
        <Kpi label="Pipeline status" value={running ? "Running" : runs ? "Idle" : "…"}
          note={running ? "A run is in progress" : "Waiting for the next upload or schedule"} />
        <Kpi label="Last successful run" value={lastOk ? when(lastOk.stopped) : "–"}
          note={lastOk ? `Triggered by ${lastOk.trigger}` : "No successful run in the last 15"} />
        <Kpi label="Failed runs (last 15)" value={runs ? String(failed) : "…"} note="Failures also alert by SNS" />
      </div>
      <section className="card">
        <div className="card-head">
          <div>
            <h2>Pipeline runs</h2>
            <p className="desc">Step Functions executions, newest first. Refreshes every 10 seconds.</p>
          </div>
          <button className="primary" disabled={busy || running} onClick={runNow}>
            {running ? "Run in progress" : busy ? "Starting…" : "Run pipeline now"}
          </button>
        </div>
        {msg && <p className={msg.ok ? "notice good" : "notice critical"} role="status">{msg.text}</p>}
        {!runs ? <Loading error={runsError} /> : runs.length === 0 ? <p className="muted">No runs yet.</p> : (
          <div className="table-wrap tall">
            <table>
              <thead><tr><th className="l">Status</th><th className="l">Trigger</th><th className="l">Started</th>
                <th>Duration</th><th className="l">Error</th></tr></thead>
              <tbody>
                {runs.map((r) => (
                  <tr key={r.name}>
                    <td className="l"><Status value={r.status} /></td>
                    <td className="l mono">{r.trigger}</td>
                    <td className="l">{when(r.started)}</td>
                    <td>{duration(r.started, r.stopped)}</td>
                    <td className="l wrap">{r.error ?? ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <section className="card">
        <h2>Layer reconciliation</h2>
        <p className="desc">
          Bronze files against the Silver tables built from them. After deduplication every Silver row must have
          a unique business key; rows from uploads show how much of each table came from uploaded corrections.
        </p>
        {!recon ? <Loading error={reconError} /> : (
          <div className="table-wrap">
            <table>
              <thead><tr><th className="l">Table</th><th>Bronze files</th><th>Bronze MB</th><th>Upload files</th>
                <th>Silver rows</th><th>Rows from uploads</th><th className="l">Keys unique</th><th className="l">Silver built</th></tr></thead>
              <tbody>
                {recon.map((r) => (
                  <tr key={r.table}>
                    <td className="l mono">{r.table}</td>
                    <td>{r.bronze_files.toLocaleString()}</td>
                    <td>{r.bronze_mb.toLocaleString()}</td>
                    <td>{r.upload_files}</td>
                    <td>{r.silver_rows?.toLocaleString() ?? "–"}</td>
                    <td>{r.silver_from_uploads?.toLocaleString() ?? "–"}</td>
                    <td className="l"><Status value={r.unique_keys ? "SUCCEEDED" : "FAILED"} /></td>
                    <td className="l">{when(r.silver_processed_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
