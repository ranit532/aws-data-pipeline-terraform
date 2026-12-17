import { useState, type ReactNode } from "react";

export interface Column {
  key: string;
  label: string;
  format?: (v: unknown) => string;
}

/** A chart with its own table view: the same rows, readable without colour. */
export function ChartCard(props: {
  title: string;
  description?: string;
  rows: Record<string, unknown>[];
  columns: Column[];
  children: ReactNode;
}) {
  const [table, setTable] = useState(false);
  return (
    <section className="card">
      <div className="card-head">
        <div>
          <h2>{props.title}</h2>
          {props.description && <p className="desc">{props.description}</p>}
        </div>
        <button className="toggle" onClick={() => setTable(!table)} aria-pressed={table}>
          {table ? "Show chart" : "Show table"}
        </button>
      </div>
      {table ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>{props.columns.map((c) => <th key={c.key}>{c.label}</th>)}</tr>
            </thead>
            <tbody>
              {props.rows.map((r, i) => (
                <tr key={i}>
                  {props.columns.map((c) => (
                    <td key={c.key}>{c.format ? c.format(r[c.key]) : String(r[c.key] ?? "–")}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        props.children
      )}
    </section>
  );
}

export function Legend({ items }: { items: { label: string; color: string }[] }) {
  return (
    <div className="legend">
      {items.map((i) => (
        <span key={i.label}><i style={{ background: i.color }} />{i.label}</span>
      ))}
    </div>
  );
}

export function Kpi(props: { label: string; value: string; note?: string }) {
  return (
    <section className="card kpi">
      <div className="label">{props.label}</div>
      <div className="value">{props.value}</div>
      {props.note && <div className="note">{props.note}</div>}
    </section>
  );
}

interface TipPayload { name?: string | number; value?: unknown; color?: string; dataKey?: unknown; payload?: Record<string, unknown> }

/** Tooltip in text inks; a colour swatch carries series identity. */
export function makeTooltip(format: (v: unknown) => string, labelFor?: (key: string) => string) {
  return function Tip({ active, payload, label }: { active?: boolean; payload?: readonly TipPayload[]; label?: unknown }) {
    if (!active || !payload?.length) return null;
    const rows = payload.filter((p) => p.value != null && String(p.dataKey) !== "_base");
    return (
      <div className="tooltip">
        <div className="t">{String(label)}</div>
        {rows.map((p) => (
          <div className="row" key={String(p.dataKey)}>
            <span><i style={{ width: 8, height: 8, borderRadius: 2, background: p.color, display: "inline-block" }} />
              {labelFor ? labelFor(String(p.dataKey)) : String(p.name)}</span>
            <span>{format(p.value)}</span>
          </div>
        ))}
      </div>
    );
  };
}

export function Loading({ error }: { error?: string | null }) {
  return error ? <p className="error">Could not load data: {error}</p> : <p className="muted">Loading…</p>;
}
