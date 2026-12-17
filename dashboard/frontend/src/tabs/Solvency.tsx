import { useState } from "react";
import type { Meta, Row } from "../api";
import { ChartCard, Loading } from "../components/ChartCard";
import { DivergingBars, EntityLines } from "../components/charts";
import { gbpM, gbpTick, pct, pivot, pts } from "../format";
import { ENTITY_ORDER, useTheme } from "../theme";
import { useApi } from "../useApi";

interface Drivers { entity: string; quarter: string; drivers: Row[]; scr_modules: Row[] }
const ACRONYMS: Record<string, string> = { scr: "SCR", bscr: "BSCR", lac: "LAC" };
const label = (s: unknown) => String(s).toLowerCase().split("_").map((w, i) =>
  ACRONYMS[w] ?? (i === 0 ? w.charAt(0).toUpperCase() + w.slice(1) : w)).join(" ");

export default function Solvency({ meta }: { meta: Meta }) {
  const theme = useTheme();
  const [entity, setEntity] = useState("UKG");
  const [quarter, setQuarter] = useState(meta.latest_quarter ?? "");
  const { data, error } = useApi<Row[]>("/api/solvency");
  const { data: drv } = useApi<Drivers>(`/api/solvency-drivers?entity=${entity}&quarter=${quarter}`);
  if (!data) return <Loading error={error} />;

  const ratios = pivot(data, "reporting_quarter", "entity_code", "solvency_ratio");
  const entities = ENTITY_ORDER.filter((e) => data.some((r) => r.entity_code === e));
  const current = data.find((r) => r.entity_code === entity && r.reporting_quarter === quarter);
  const driverRows = (drv?.drivers ?? []).filter((r) => Math.abs(Number(r.ratio_impact)) > 1e-6)
    .map((r) => ({ ...r, driver_label: label(r.driver) }));
  const scrRows = (drv?.scr_modules ?? []).map((r) => ({ ...r, module_label: label(r.module) }));

  return (
    <>
      <div className="grid" style={{ marginBottom: 16 }}>
        <ChartCard title="Solvency II ratio by entity"
          description="Eligible own funds / SCR, after the tiering limits. The dashed line is the 100% requirement."
          rows={ratios} columns={[{ key: "reporting_quarter", label: "Quarter" }, ...entities.map((e) => ({ key: e, label: e, format: (v: unknown) => pct(v) }))]}>
          <EntityLines theme={theme} rows={ratios} entities={entities} format={(v) => pct(v)} tick={(v) => pct(v, 0)}
            reference={{ y: 1, label: "100% SCR" }} />
        </ChartCard>
      </div>
      <div className="filters">
        <label>Entity
          <select value={entity} onChange={(e) => setEntity(e.target.value)}>
            {meta.entities.map((e) => <option key={e.entity_code} value={e.entity_code}>{e.entity_code} · {e.entity_name}</option>)}
          </select>
        </label>
        <label>Quarter
          <select value={quarter} onChange={(e) => setQuarter(e.target.value)}>
            {[...meta.quarters].reverse().slice(0, -1).map((q) => <option key={q}>{q}</option>)}
          </select>
        </label>
        {current && <span className="muted">
          Ratio {pct(current.solvency_ratio)} · before tiering limits {pct(current.solvency_ratio_before_tiering)} ·
          MCR cover {pct(current.mcr_coverage_ratio, 0)}
        </span>}
      </div>
      <div className="grid">
        <ChartCard title={`What moved ${entity}'s ratio in ${quarter}`}
          description={drv?.drivers?.length ? `From ${pct(drv.drivers[0].opening_solvency_ratio)} to ${pct(drv.drivers[0].closing_solvency_ratio)}, in ratio points. Impacts add up to the change.` : "Ratio points"}
          rows={driverRows} columns={[{ key: "driver_label", label: "Driver" }, { key: "driver_group", label: "Group" },
            { key: "ratio_impact", label: "Impact", format: pts }]}>
          {drv ? <DivergingBars theme={theme} rows={driverRows} category="driver_label" value="ratio_impact"
            format={pts} tick={(v) => `${(Number(v) * 100).toFixed(0)} pts`} goodLabel="Raises the ratio" badLabel="Lowers the ratio" />
            : <Loading />}
        </ChartCard>
        <ChartCard title={`SCR by risk module, ${entity} ${quarter}`}
          description="Standard formula, GBP. Diversification and loss-absorbing adjustments reduce the total."
          rows={scrRows} columns={[{ key: "module_label", label: "Module" }, { key: "amount_gbp", label: "GBP", format: gbpM }]}>
          {drv ? <DivergingBars theme={theme} rows={scrRows} category="module_label" value="amount_gbp"
            format={gbpM} tick={gbpTick} positiveIsGood={false}
            goodLabel="Reduces the SCR" badLabel="Adds to the SCR" /> : <Loading />}
        </ChartCard>
      </div>
    </>
  );
}
