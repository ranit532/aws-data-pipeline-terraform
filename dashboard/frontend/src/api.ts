export async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(path);
  if (!res.ok) throw new Error(`${res.status} ${(await res.text()).slice(0, 200)}`);
  return res.json() as Promise<T>;
}

export async function postJson<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = await res.text();
    try { detail = JSON.parse(detail).detail ?? detail; } catch { /* plain text */ }
    throw new Error(String(detail));
  }
  return res.json() as Promise<T>;
}

export type Row = Record<string, string | number | null>;

export interface Meta {
  entities: { entity_code: string; entity_name: string; local_currency: string; country: string }[];
  quarters: string[];
  latest_quarter: string | null;
  agent_enabled: boolean;
}

export async function postForm<T>(path: string, body: FormData): Promise<T> {
  const res = await fetch(path, { method: "POST", body });
  if (!res.ok) {
    let detail = await res.text();
    try { detail = JSON.parse(detail).detail ?? detail; } catch { /* plain text */ }
    throw new Error(String(detail));
  }
  return res.json() as Promise<T>;
}
