import { useState } from "react";
import type { Meta, Row } from "../api";
import { ChartCard, Loading } from "../components/ChartCard";
import { EntityLines, Waterfall } from "../components/charts";
import { gbpM, gbpTick, pivot } from "../format";
import { ENTITY_ORDER, useTheme } from "../theme";
import { useApi } from "../useApi";

interface CsmData { quarter: string; walk: Row[]; trend: Row[]; by_model: Row[] }

export default function Ifrs17({ meta }: { meta: Meta }) {
  const theme = useTheme();
  const [quarter, setQuarter] = useState(meta.latest_quarter ?? "");
  const [entity, setEntity] = useState("ALL");
  const { data, error } = useApi<CsmData>(`/api/csm?quarter=${quarter}`);
  if (!data) return <Loading error={error} />;

  const walkRows = data.walk.filter((r) => entity === "ALL" || r.entity_code === entity);
  const sum = (k: string) => walkRows.reduce((a, r) => a + Number(r[k] ?? 0), 0);
  const steps = [
    { label: "Opening", value: sum("opening"), total: true },
    { label: "New business", value: sum("new_business") },
    { label: "Accretion", value: sum("interest_accretion") },
    { label: "Estimates", value: sum("changes_in_estimates") },
    { label: "Release", value: sum("release") },
    { label: "Closing", value: sum("closing"), total: true },
  ];
  const trend = pivot(data.trend, "reporting_quarter", "entity_code", "csm_closing_gbp");
  const entities = ENTITY_ORDER.filter((e) => data.trend.some((r) => r.entity_code === e));

  return (
    <>
      <div className="filters">
        <label>Quarter
          <select value={quarter} onChange={(e) => setQuarter(e.target.value)}>
            {[...meta.quarters].reverse().map((q) => <option key={q}>{q}</option>)}
          </select>
        </label>
        <label>Entity
          <select value={entity} onChange={(e) => setEntity(e.target.value)}>
            <option value="ALL">All entities</option>
            {meta.entities.map((e) => <option key={e.entity_code} value={e.entity_code}>{e.entity_code} · {e.entity_name}</option>)}
          </select>
        </label>
      </div>
      <div className="grid">
        <ChartCard title={`CSM roll-forward, ${data.quarter}`}
          description="Contractual service margin (unearned profit): opening + new business + interest accretion ± changes in estimates − release to profit. GBP at closing rates."
          rows={steps} columns={[{ key: "label", label: "Movement" }, { key: "value", label: "GBP", format: gbpM }]}>
          <Waterfall theme={theme} steps={steps} format={gbpM} tick={gbpTick} />
        </ChartCard>
        <ChartCard title="Closing CSM by entity" description="GBP at each quarter's closing rate"
          rows={trend} columns={[{ key: "reporting_quarter", label: "Quarter" }, ...entities.map((e) => ({ key: e, label: e, format: gbpM }))]}>
          <EntityLines theme={theme} rows={trend} entities={entities} format={gbpM} tick={gbpTick} />
        </ChartCard>
        <ChartCard title={`CSM by measurement model, ${data.quarter}`}
          description="GMM / VFA carry a CSM; PAA business does not. Onerous groups carry a loss component instead."
          rows={data.by_model} columns={[{ key: "measurement_model", label: "Model" },
            { key: "profitability_group", label: "Profitability group" },
            { key: "csm_closing_gbp", label: "Closing CSM", format: gbpM }]}>
          <div className="table-wrap">
            <table>
              <thead><tr><th>Model</th><th className="l">Profitability group</th><th>Closing CSM</th></tr></thead>
              <tbody>{data.by_model.map((r, i) => (
                <tr key={i}><td>{r.measurement_model}</td><td className="l">{String(r.profitability_group).replace(/_/g, " ").toLowerCase()}</td>
                  <td>{gbpM(r.csm_closing_gbp)}</td></tr>))}</tbody>
            </table>
          </div>
        </ChartCard>
      </div>
    </>
  );
}
