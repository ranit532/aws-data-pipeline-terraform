import { useRef, useState, type DragEvent } from "react";
import { postForm } from "../api";
import { Loading } from "../components/ChartCard";
import { Status } from "../components/Status";
import { when } from "../format";
import { useApi } from "../useApi";
import { usePoll } from "../usePoll";

interface TableSpec { table: string; key: string; columns: string[] }
interface Upload { status: string; table: string; file: string; at: string | null; rows: number | null; detail: string | null }

const LABEL: Record<string, string> = {
  policies: "Policies", premium_transactions: "Premium transactions", claims: "Claims",
  claim_payments: "Claim payments", expenses: "Expenses",
};

export default function Uploads() {
  const { data: spec, error: specError } = useApi<{ max_mb: number; tables: TableSpec[] }>("/api/uploads/tables");
  const { data: recent, error: recentError, reload } = usePoll<Upload[]>("/api/uploads", 10000);
  const [table, setTable] = useState("claims");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const [drag, setDrag] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  if (!spec) return <Loading error={specError} />;
  const current = spec.tables.find((t) => t.table === table) ?? spec.tables[0];

  const pick = (f: File | undefined) => { if (f) { setFile(f); setResult(null); } };
  const onDrop = (e: DragEvent) => { e.preventDefault(); setDrag(false); pick(e.dataTransfer.files[0]); };
  const template = () => {
    const url = URL.createObjectURL(new Blob([current.columns.join(",") + "\n"], { type: "text/csv" }));
    const a = Object.assign(document.createElement("a"), { href: url, download: `${current.table}_template.csv` });
    a.click();
    URL.revokeObjectURL(url);
  };
  const send = async () => {
    if (!file) return;
    setBusy(true);
    setResult(null);
    try {
      const fd = new FormData();
      fd.append("table", table);
      fd.append("file", file);
      const r = await postForm<{ rows: number; message: string }>("/api/uploads", fd);
      setResult({ ok: true, text: `${r.rows.toLocaleString()} rows validated. ${r.message}` });
      setFile(null);
      if (input.current) input.current.value = "";
      reload();
    } catch (e) {
      setResult({ ok: false, text: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <div className="grid two">
        <section className="card">
          <h2>Upload data</h2>
          <p className="desc">
            Add or correct policy, premium, claims or expense records. The file is validated here, landed in
            Bronze, and the pipeline runs automatically: Silver, data quality checks and the IFRS 17 /
            Solvency II marts are rebuilt so every layer stays in sync.
          </p>
          <div className="form">
            <label>Dataset
              <select value={table} onChange={(e) => { setTable(e.target.value); setResult(null); }}>
                {spec.tables.map((t) => <option key={t.table} value={t.table}>{LABEL[t.table] ?? t.table}</option>)}
              </select>
            </label>
            <div className={`drop${drag ? " over" : ""}`} onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
              onDragLeave={() => setDrag(false)} onDrop={onDrop} onClick={() => input.current?.click()}
              role="button" tabIndex={0} onKeyDown={(e) => e.key === "Enter" && input.current?.click()}>
              <input ref={input} type="file" accept=".csv,.gz" hidden onChange={(e) => pick(e.target.files?.[0])} />
              {file
                ? <><strong>{file.name}</strong><span className="muted">{(file.size / 1048576).toFixed(2)} MB</span></>
                : <><strong>Drop a CSV here or click to choose</strong>
                    <span className="muted">.csv or .csv.gz, up to {spec.max_mb} MB</span></>}
            </div>
            <div className="actions">
              <button className="primary" disabled={!file || busy} onClick={send}>
                {busy ? "Validating and uploading…" : "Upload and run pipeline"}
              </button>
              <button className="secondary" onClick={template}>Download {LABEL[current.table]} template</button>
            </div>
            {result && <p className={result.ok ? "notice good" : "notice critical"} role="status">
              <span aria-hidden="true">{result.ok ? "✓ " : "✕ "}</span>{result.text}</p>}
          </div>
        </section>
        <section className="card">
          <h2>File format: {LABEL[current.table]}</h2>
          <p className="desc">
            Header row with these columns, in this order. Dates are YYYY-MM-DD, booleans true/false, entity codes
            UKL, UKG, IEL, DEH or FRG. A row whose <code>{current.key}</code> already exists replaces it.
          </p>
          <ol className="columns">
            {current.columns.map((c) => <li key={c}><code>{c}</code>{c === current.key && <span className="badge">key</span>}</li>)}
          </ol>
        </section>
      </div>
      <section className="card">
        <div className="card-head">
          <div>
            <h2>Recent uploads</h2>
            <p className="desc">Refreshes every 10 seconds. Rejected files are kept for 30 days with the reason.</p>
          </div>
          <button className="toggle" onClick={reload}>Refresh</button>
        </div>
        {!recent ? <Loading error={recentError} /> : recent.length === 0 ? <p className="muted">No uploads yet.</p> : (
          <div className="table-wrap tall">
            <table>
              <thead><tr><th className="l">Status</th><th className="l">Dataset</th><th className="l">File</th>
                <th>Rows</th><th className="l">Received</th><th className="l">Detail</th></tr></thead>
              <tbody>
                {recent.map((u, i) => (
                  <tr key={i}>
                    <td className="l"><Status value={u.status} /></td>
                    <td className="l">{LABEL[u.table] ?? u.table}</td>
                    <td className="l mono">{u.file}</td>
                    <td>{u.rows?.toLocaleString() ?? "–"}</td>
                    <td className="l">{when(u.at)}</td>
                    <td className="l wrap">{u.detail ?? ""}</td>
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
