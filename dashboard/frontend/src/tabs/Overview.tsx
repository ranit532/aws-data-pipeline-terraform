import type { Row } from "../api";
import { ChartCard, Kpi, Loading } from "../components/ChartCard";
import { Columns, EntityLines } from "../components/charts";
import { gbpM, gbpTick, pct, pivot, ratio } from "../format";
import { ENTITY_ORDER, useTheme } from "../theme";
import { useApi } from "../useApi";

interface OverviewData {
  quarter: string; year: string; pbt_ytd_gbp: number; pbt_by_quarter: Row[];
  solvency: { group_ratio: number; eligible_own_funds_gbp: number; scr_gbp: number };
  csm: { csm_gbp: number; release_gbp: number }; claims_ae_ytd: number;
}

export default function Overview() {
  const theme = useTheme();
  const { data, error } = useApi<OverviewData>("/api/overview");
  const { data: pbt } = useApi<Row[]>("/api/pbt");
  if (!data) return <Loading error={error} />;
  const byEntity = pivot(pbt ?? [], "reporting_quarter", "entity_code", "profit_before_tax_gbp");
  const entities = ENTITY_ORDER.filter((e) => (pbt ?? []).some((r) => r.entity_code === e));
  return (
    <>
      <div className="kpis">
        <Kpi label={`Group profit before tax, ${data.year} to date`} value={gbpM(data.pbt_ytd_gbp)}
          note="IFRS 17 basis, GBP at average FX rates" />
        <Kpi label={`Group Solvency II ratio, ${data.quarter}`} value={pct(data.solvency.group_ratio, 0)}
          note={`Eligible own funds ${gbpM(data.solvency.eligible_own_funds_gbp)} / SCR ${gbpM(data.solvency.scr_gbp)}`} />
        <Kpi label={`Contractual service margin, ${data.quarter}`} value={gbpM(data.csm.csm_gbp)}
          note={`${gbpM(data.csm.release_gbp)} released to profit this quarter`} />
        <Kpi label={`Claims actual / expected, ${data.year}`} value={ratio(data.claims_ae_ytd)}
          note="Above 1.000 means claims ran worse than the valuation assumed" />
      </div>
      <div className="grid">
        <ChartCard title="Group profit before tax by quarter" description="GBP, all entities"
          rows={data.pbt_by_quarter} columns={[{ key: "reporting_quarter", label: "Quarter" },
            { key: "revenue_gbp", label: "Insurance revenue", format: gbpM }, { key: "pbt_gbp", label: "PBT", format: gbpM }]}>
          <Columns theme={theme} rows={data.pbt_by_quarter} x="reporting_quarter" y="pbt_gbp" name="Profit before tax"
            format={gbpM} tick={gbpTick} />
        </ChartCard>
        <ChartCard title="Profit before tax by entity" description="GBP per quarter"
          rows={byEntity} columns={[{ key: "reporting_quarter", label: "Quarter" },
            ...entities.map((e) => ({ key: e, label: e, format: gbpM }))]}>
          <EntityLines theme={theme} rows={byEntity} entities={entities} format={gbpM} tick={gbpTick} height={240} />
        </ChartCard>
      </div>
    </>
  );
}
