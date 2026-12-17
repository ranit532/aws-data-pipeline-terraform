import { useCallback, useEffect, useState } from "react";
import { getJson } from "./api";

/** Fetch a path now and every `ms` milliseconds; `reload()` fetches at once. */
export function usePoll<T>(path: string, ms: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  useEffect(() => {
    let live = true;
    getJson<T>(path)
      .then((d) => { if (live) { setData(d); setError(null); } })
      .catch((e: Error) => live && setError(e.message));
    const id = window.setTimeout(reload, ms);
    return () => { live = false; window.clearTimeout(id); };
  }, [path, ms, tick, reload]);
  return { data, error, reload };
}
