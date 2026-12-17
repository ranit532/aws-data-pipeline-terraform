import { useEffect, useState } from "react";
import type { Meta } from "./api";
import { useApi } from "./useApi";
import { Loading } from "./components/ChartCard";
import { Logo } from "./components/Logo";
import Overview from "./tabs/Overview";
import Ifrs17 from "./tabs/Ifrs17";
import Solvency from "./tabs/Solvency";
import ActualVsExpected from "./tabs/ActualVsExpected";
import Ask from "./tabs/Ask";
import Uploads from "./tabs/Uploads";
import Pipeline from "./tabs/Pipeline";

const TABS = ["Overview", "IFRS 17", "Solvency II", "Actual vs expected", "Ask the data",
  "Data uploads", "Pipeline & reconciliation"] as const;
type Tab = (typeof TABS)[number];
// Operations tabs work before the Gold layer exists (e.g. on a fresh deployment).
const OPS: readonly Tab[] = ["Data uploads", "Pipeline & reconciliation"];

export default function App() {
  const slug = (t: string) => t.toLowerCase().replace(/[^a-z0-9]+/g, "-");
  const fromHash = () => TABS.find((t) => slug(t) === window.location.hash.slice(1)) ?? "Overview";
  const [tab, setTabState] = useState<Tab>(fromHash);
  const setTab = (t: Tab) => { window.location.hash = slug(t); setTabState(t); };
  useEffect(() => {
    const on = () => setTabState(fromHash());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const { data: meta, error } = useApi<Meta>("/api/meta");
  return (
    <>
      <header className="masthead">
        <div className="brand">
          <Logo />
          <div>
            <div className="product">Actuarial Data Platform</div>
            <div className="tagline">IFRS 17 · Solvency II · Actual vs expected</div>
          </div>
        </div>
        <div className="context">
          {meta?.latest_quarter
            ? <><span className="pill">Valuation {meta.latest_quarter}</span>
                <span className="pill">{meta.entities.length} entities</span></>
            : <span className="pill">Gold layer on Amazon Athena</span>}
        </div>
      </header>
      <nav role="tablist" className="tabs">
        {TABS.map((t, i) => (
          <button key={t} role="tab" aria-selected={t === tab} onClick={() => setTab(t)}
            className={i === 5 ? "sep" : undefined}>{t}</button>
        ))}
      </nav>
      <main>
        {OPS.includes(tab) ? (
          <>
            {tab === "Data uploads" && <Uploads />}
            {tab === "Pipeline & reconciliation" && <Pipeline />}
          </>
        ) : !meta ? (
          <Loading error={error && `${error}. If this is a new deployment, run the pipeline first (Pipeline & reconciliation tab).`} />
        ) : (
          <>
            {tab === "Overview" && <Overview />}
            {tab === "IFRS 17" && <Ifrs17 meta={meta} />}
            {tab === "Solvency II" && <Solvency meta={meta} />}
            {tab === "Actual vs expected" && <ActualVsExpected meta={meta} />}
            {tab === "Ask the data" && <Ask meta={meta} />}
          </>
        )}
      </main>
      <footer>Synthetic data for demonstration. Figures in GBP unless stated.</footer>
    </>
  );
}
