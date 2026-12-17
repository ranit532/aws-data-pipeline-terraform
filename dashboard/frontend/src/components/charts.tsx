import {
  Bar, BarChart, CartesianGrid, Cell, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import type { Theme } from "../theme";
import { entityColor } from "../theme";
import { Legend, makeTooltip } from "./ChartCard";

const axis = (t: Theme) => ({ stroke: t["--grid"], tick: { fill: t["--text-secondary"], fontSize: 12 }, tickLine: false });

/** One line per entity over quarters. Lines 2px, markers on hover only. */
export function EntityLines(props: {
  theme: Theme; rows: Record<string, unknown>[]; entities: string[]; format: (v: unknown) => string;
  tick: (v: unknown) => string; reference?: { y: number; label: string }; height?: number;
}) {
  const t = props.theme;
  return (
    <>
      <ResponsiveContainer width="100%" height={props.height ?? 280}>
        <LineChart data={props.rows} margin={{ top: 8, right: 16, left: 4, bottom: 0 }}>
          <CartesianGrid vertical={false} stroke={t["--grid"]} />
          <XAxis dataKey="reporting_quarter" {...axis(t)} interval="preserveStartEnd" minTickGap={24} />
          <YAxis {...axis(t)} axisLine={false} tickFormatter={props.tick} width={56}
            domain={props.reference
              ? [(lo: number) => Math.min(lo, props.reference!.y), (hi: number) => Math.max(hi, props.reference!.y)]
              : ["auto", "auto"]} />
          {props.reference && (
            <ReferenceLine y={props.reference.y} stroke={t["--text-secondary"]} strokeDasharray="4 4"
              label={{ value: props.reference.label, position: "insideBottomRight", fill: t["--text-secondary"], fontSize: 11 }} />
          )}
          <Tooltip content={makeTooltip(props.format)} cursor={{ stroke: t["--text-secondary"], strokeWidth: 1 }} />
          {props.entities.map((e) => (
            <Line key={e} dataKey={e} name={e} stroke={entityColor(t, e)} strokeWidth={2} dot={false}
              activeDot={{ r: 4, strokeWidth: 2, stroke: t["--surface-1"] }} isAnimationActive={false} />
          ))}
        </LineChart>
      </ResponsiveContainer>
      <Legend items={props.entities.map((e) => ({ label: e, color: entityColor(t, e) }))} />
    </>
  );
}

/**
 * Waterfall: opening, signed movements, closing. Movements use the diverging
 * pair (increase / decrease); totals use the first series slot.
 */
export function Waterfall(props: {
  theme: Theme; steps: { label: string; value: number; total?: boolean }[]; format: (v: unknown) => string;
  tick: (v: unknown) => string; height?: number; layout?: "horizontal" | "vertical";
}) {
  const t = props.theme;
  let running = 0;
  const data = props.steps.map((s) => {
    if (s.total) {
      running = s.value;
      return { label: s.label, _base: Math.min(0, s.value), value: Math.abs(s.value), signed: s.value, kind: "total" };
    }
    const start = running;
    running += s.value;
    return { label: s.label, _base: Math.min(start, running), value: Math.abs(s.value), signed: s.value,
      kind: s.value >= 0 ? "up" : "down" };
  });
  const color = (k: string) => (k === "total" ? t["--total"] : k === "up" ? t["--div-pos"] : t["--div-neg"]);
  const Tip = ({ active, payload }: { active?: boolean; payload?: readonly { payload: { label: string; signed: number; kind: string } }[] }) =>
    active && payload?.length ? (
      <div className="tooltip"><div className="t">{payload[0].payload.label}</div>
        <div>{payload[0].payload.kind === "total" ? "" : payload[0].payload.signed >= 0 ? "+" : ""}{props.format(payload[0].payload.signed)}</div>
      </div>
    ) : null;
  return (
    <>
      <ResponsiveContainer width="100%" height={props.height ?? 280}>
        <BarChart data={data} margin={{ top: 8, right: 16, left: 4, bottom: 0 }} barCategoryGap={6}>
          <CartesianGrid vertical={false} stroke={t["--grid"]} />
          <XAxis dataKey="label" {...axis(t)} interval={0} fontSize={11} />
          <YAxis {...axis(t)} axisLine={false} tickFormatter={props.tick} width={56} />
          <Tooltip content={<Tip />} cursor={{ fill: t["--grid"], opacity: 0.5 }} />
          <Bar dataKey="_base" stackId="w" fill="transparent" isAnimationActive={false} />
          <Bar dataKey="value" stackId="w" radius={[4, 4, 4, 4]} isAnimationActive={false}>
            {data.map((d, i) => <Cell key={i} fill={color(d.kind)} />)}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
      <Legend items={[{ label: "Balance", color: t["--total"] }, { label: "Increase", color: t["--div-pos"] },
        { label: "Decrease", color: t["--div-neg"] }]} />
    </>
  );
}

/** Horizontal bars diverging from a baseline (0, or e.g. 1.0 for A/E ratios). */
export function DivergingBars(props: {
  theme: Theme; rows: Record<string, unknown>[]; category: string; value: string; baseline?: number;
  format: (v: unknown) => string; tick: (v: unknown) => string; positiveIsGood?: boolean; height?: number;
  goodLabel: string; badLabel: string;
}) {
  const t = props.theme;
  const base = props.baseline ?? 0;
  const good = props.positiveIsGood ?? true;
  // Plot the deviation from the baseline so every bar starts at the baseline.
  const data = props.rows.map((r) => ({ ...r, _dev: Number(r[props.value]) - base }));
  const fill = (dev: number) => ((dev >= 0) === good ? t["--div-pos"] : t["--div-neg"]);
  const rowsH = Math.max(props.rows.length * 30 + 40, 160);
  const Tip = ({ active, payload }: { active?: boolean; payload?: readonly { payload: Record<string, unknown> }[] }) =>
    active && payload?.length ? (
      <div className="tooltip"><div className="t">{String(payload[0].payload[props.category])}</div>
        <div>{props.format(payload[0].payload[props.value])}</div></div>
    ) : null;
  return (
    <>
      <ResponsiveContainer width="100%" height={props.height ?? rowsH}>
        <BarChart data={data} layout="vertical" margin={{ top: 4, right: 24, left: 8, bottom: 0 }} barCategoryGap={6}>
          <CartesianGrid horizontal={false} stroke={t["--grid"]} />
          <XAxis type="number" {...axis(t)} tickFormatter={(v) => props.tick(Number(v) + base)} />
          <YAxis type="category" dataKey={props.category} {...axis(t)} axisLine={false} width={190} fontSize={11.5} />
          <ReferenceLine x={0} stroke={t["--text-secondary"]} />
          <Tooltip content={<Tip />} cursor={{ fill: t["--grid"], opacity: 0.5 }} />
          <Bar dataKey="_dev" radius={4} isAnimationActive={false}>
            {data.map((r, i) => <Cell key={i} fill={fill(r._dev)} />)}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
      <Legend items={[{ label: props.goodLabel, color: t["--div-pos"] }, { label: props.badLabel, color: t["--div-neg"] }]} />
    </>
  );
}

/** Single-series column chart (no legend needed). */
export function Columns(props: {
  theme: Theme; rows: Record<string, unknown>[]; x: string; y: string; format: (v: unknown) => string;
  tick: (v: unknown) => string; height?: number; name: string;
}) {
  const t = props.theme;
  return (
    <ResponsiveContainer width="100%" height={props.height ?? 260}>
      <BarChart data={props.rows} margin={{ top: 8, right: 16, left: 4, bottom: 0 }} barCategoryGap={4}>
        <CartesianGrid vertical={false} stroke={t["--grid"]} />
        <XAxis dataKey={props.x} {...axis(t)} interval="preserveStartEnd" minTickGap={16} />
        <YAxis {...axis(t)} axisLine={false} tickFormatter={props.tick} width={56} />
        <ReferenceLine y={0} stroke={t["--text-secondary"]} />
        <Tooltip content={makeTooltip(props.format, () => props.name)} cursor={{ fill: t["--grid"], opacity: 0.5 }} />
        <Bar dataKey={props.y} name={props.name} radius={[4, 4, 0, 0]} isAnimationActive={false}>
          {props.rows.map((r, i) => <Cell key={i} fill={Number(r[props.y]) < 0 ? t["--div-neg"] : t["--series-1"]} />)}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}
