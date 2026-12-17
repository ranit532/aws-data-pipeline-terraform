import { useEffect, useState } from "react";

// SVG presentation attributes don't resolve CSS variables, so read the current
// values and re-read them when the colour scheme changes.
const VARS = ["--series-1", "--series-2", "--series-3", "--series-4", "--series-5",
  "--div-pos", "--div-neg", "--div-mid", "--total", "--grid", "--text-secondary", "--text-primary", "--surface-1"] as const;

export type Theme = Record<(typeof VARS)[number], string>;

function read(): Theme {
  const s = getComputedStyle(document.documentElement);
  return Object.fromEntries(VARS.map((v) => [v, s.getPropertyValue(v).trim()])) as Theme;
}

export function useTheme(): Theme {
  const [theme, setTheme] = useState<Theme>(read);
  useEffect(() => {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const on = () => setTheme(read());
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  return theme;
}

/** Colour follows the entity, never its rank: a fixed slot per entity code. */
export const ENTITY_ORDER = ["UKL", "UKG", "IEL", "DEH", "FRG"];
export function entityColor(theme: Theme, code: string): string {
  const i = ENTITY_ORDER.indexOf(code);
  return theme[`--series-${(i < 0 ? 0 : i) + 1}` as keyof Theme] ?? theme["--series-1"];
}
