import { useState } from "react";
import type { Meta, Row } from "../api";
import { ChartCard, Loading } from "../components/ChartCard";
import { DivergingBars, EntityLines } from "../components/charts";
import { gbpM, pivot, ratio } from "../format";
import { ENTITY_ORDER, useTheme } from "../theme";
import { useApi } from "../useApi";

interface Ave { year: string; by_product: Row[]; trend: Row[] }

export default function ActualVsExpected({ meta }: { meta: Meta }) {
  const theme = useTheme();
  const years = [...new Set(meta.quarters.map((q) => q.slice(0, 4)))].reverse();
  const [year, setYear] = useState(years[0]);
  const { data, error } = useApi<Ave>(`/api/ave?quarter=${year}Q4`);
  if (!data) return <Loading error={error} />;
  const trend = pivot(data.trend, "reporting_quarter", "entity_code", "ae_ratio");
  const entities = ENTITY_ORDER.filter((e) => data.trend.some((r) => r.entity_code === e));
  return (
    <>
      <div className="filters">
        <label>Year
          <select value={year} onChange={(e) => setYear(e.target.value)}>{years.map((y) => <option key={y}>{y}</option>)}</select>
        </label>
      </div>
      <div className="grid">
        <ChartCard title={`Claims actual / expected by product, ${data.year}`}
          description="Actual claims paid (excluding surrenders) over the valuation's expected claims. 1.000 = as expected."
          rows={data.by_product} columns={[{ key: "product_code", label: "Product" },
            { key: "expected_claims_gbp", label: "Expected", format: gbpM }, { key: "actual_claims_gbp", label: "Actual", format: gbpM },
            { key: "ae_ratio", label: "A / E", format: ratio }, { key: "expense_variance_gbp", label: "Expense variance", format: gbpM }]}>
          <DivergingBars theme={theme} rows={data.by_product} category="product_code" value="ae_ratio" baseline={1}
            format={ratio} tick={(v) => Number(v).toFixed(2)} positiveIsGood={false}
            goodLabel="Better than expected" badLabel="Worse than expected" />
        </ChartCard>
        <ChartCard title="Claims actual / expected by entity" description="Per quarter; spikes mark catastrophe and mortality events"
          rows={trend} columns={[{ key: "reporting_quarter", label: "Quarter" }, ...entities.map((e) => ({ key: e, label: e, format: ratio }))]}>
          <EntityLines theme={theme} rows={trend} entities={entities} format={ratio} tick={(v) => Number(v).toFixed(2)}
            reference={{ y: 1, label: "as expected" }} />
        </ChartCard>
      </div>
    </>
  );
}
