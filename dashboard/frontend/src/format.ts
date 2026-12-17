const n = (v: unknown) => (typeof v === "number" ? v : Number(v));

/** GBP millions with one decimal, e.g. £12.3m */
export const gbpM = (v: unknown) =>
  v == null || Number.isNaN(n(v)) ? "–" : `${n(v) < 0 ? "−" : ""}£${(Math.abs(n(v)) / 1e6).toFixed(1)}m`;

/** Axis ticks: £850k, £2.5m, £12m (precision follows magnitude) */
export const gbpTick = (v: unknown) => {
  const a = Math.abs(n(v));
  if (a < 0.5) return "£0";
  const sign = n(v) < 0 ? "−" : "";
  if (a < 1e6) return `${sign}£${Math.round(a / 1e3)}k`;
  if (a < 1e7) return `${sign}£${(a / 1e6).toFixed(1).replace(/\.0$/, "")}m`;
  return `${sign}£${Math.round(a / 1e6)}m`;
};

/** Ratio as percent, e.g. 1.532 -> 153.2% */
export const pct = (v: unknown, digits = 1) =>
  v == null || Number.isNaN(n(v)) ? "–" : `${(n(v) * 100).toFixed(digits)}%`;

/** Ratio points, e.g. 0.031 -> +3.1 pts */
export const pts = (v: unknown) =>
  v == null ? "–" : `${n(v) >= 0 ? "+" : "−"}${Math.abs(n(v) * 100).toFixed(1)} pts`;

export const ratio = (v: unknown) => (v == null ? "–" : n(v).toFixed(3));

/** Pivot long rows (x, series, value) into wide rows for multi-series charts. */
export function pivot<T extends Record<string, unknown>>(rows: T[], x: keyof T, series: keyof T, value: keyof T) {
  const out = new Map<string, Record<string, unknown>>();
  for (const r of rows) {
    const key = String(r[x]);
    if (!out.has(key)) out.set(key, { [x as string]: key });
    out.get(key)![String(r[series])] = r[value];
  }
  return [...out.values()];
}

const toDate = (v: string | null | undefined) => {
  if (!v) return null;
  let s = v.trim().replace(" ", "T");
  if (!/[zZ]|[+-]\d\d:?\d\d$/.test(s)) s += "Z"; // Athena timestamps are UTC without a zone
  const d = new Date(s);
  return Number.isNaN(d.getTime()) ? null : d;
};

/** Local date and time, e.g. 17 Dec, 15:42 */
export const when = (v: string | null | undefined) => {
  const d = toDate(v);
  return d ? d.toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "–";
};

/** Elapsed time between two ISO stamps (or until now), e.g. 12m 05s */
export const duration = (start: string | null, end: string | null) => {
  const a = toDate(start);
  if (!a) return "–";
  const secs = Math.max(0, Math.round(((toDate(end) ?? new Date()).getTime() - a.getTime()) / 1000));
  const m = Math.floor(secs / 60);
  return m >= 60 ? `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m` : `${m}m ${String(secs % 60).padStart(2, "0")}s`;
};
