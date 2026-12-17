import { useEffect, useState } from "react";
import type { Meta } from "./api";
import { useApi } from "./useApi";
import { Loading } from "./components/ChartCard";
import Overview from "./tabs/Overview";
import Ifrs17 from "./tabs/Ifrs17";
import Solvency from "./tabs/Solvency";
import ActualVsExpected from "./tabs/ActualVsExpected";
import Ask from "./tabs/Ask";

const TABS = ["Overview", "IFRS 17", "Solvency II", "Actual vs expected", "Ask the data"] as const;
type Tab = (typeof TABS)[number];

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
      <header>
        <h1>Actuarial Data Platform</h1>
        <span className="sub">
          IFRS 17 and Solvency II reporting · Gold layer on Amazon Athena
          {meta?.latest_quarter && <> · latest valuation {meta.latest_quarter}</>}
        </span>
      </header>
      <nav role="tablist">
        {TABS.map((t) => (
          <button key={t} role="tab" aria-selected={t === tab} onClick={() => setTab(t)}>{t}</button>
        ))}
      </nav>
      <main>
        {!meta ? <Loading error={error} /> : (
          <>
            {tab === "Overview" && <Overview />}
            {tab === "IFRS 17" && <Ifrs17 meta={meta} />}
            {tab === "Solvency II" && <Solvency meta={meta} />}
            {tab === "Actual vs expected" && <ActualVsExpected meta={meta} />}
            {tab === "Ask the data" && <Ask meta={meta} />}
          </>
        )}
      </main>
    </>
  );
}
