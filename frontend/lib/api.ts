// Server components hit the backend directly (Next's rewrite only applies
// to browser requests through the Next server); client components go
// through the "/api/*" rewrite in next.config.ts for same-origin fetches.
// Uses 127.0.0.1 explicitly, not "localhost" — Node's fetch resolves
// "localhost" to ::1 first on this machine, which collides with an
// unrelated process wildcard-bound on port 8000 over IPv6.
const SERVER_API_BASE = process.env.CLIENT_API_BASE ?? "http://127.0.0.1:8000";

export function apiUrl(path: string): string {
  const base = typeof window === "undefined" ? SERVER_API_BASE : "/api";
  return `${base}${path}`;
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(apiUrl(path), { cache: "no-store", ...init });
  if (!res.ok) {
    throw new Error(`${init?.method ?? "GET"} ${path} failed: ${res.status}`);
  }
  return res.json() as Promise<T>;
}
