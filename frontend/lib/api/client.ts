// The ONE place this app talks HTTP.
//
// Layering, and why it is this way:
//
//   Server Component  ──▶  lib/api/<resource>  ──▶  FastAPI
//   Server Action     ──▶  lib/api/<resource>  ──▶  FastAPI
//   Client Component  ──▶  Server Action (writes) or props (reads)
//
// One-way. Components never build a URL, never call `fetch`, and never learn a
// backend path — they call a named function that returns a typed record. That is
// what makes a backend route rename a one-file change instead of a grep.
//
// There is no `app/api/*` proxy layer mirroring the backend's routes, on purpose:
// this app has a real backend, so a Next route handler that forwards to it is a
// second network hop and a second place for the contract to drift. The single
// exception is a handler that must physically live on the Next origin because
// something external posts to it — today that is only the Clerk webhook.
//
// Reads happen in Server Components (no client round trip); writes happen in
// Server Actions (`app/<route>/actions.ts`), which is also where the Clerk
// session is verified. The backend trusts what it is handed, so a write path that
// skips an action skips authentication.
//
// Server-only, enforced: the browser never talks to FastAPI. Every request
// carries `CLIENT_API_SECRET` as `X-Internal-Token`, and the backend refuses
// anything without it (`deps.require_internal_caller`) — that is what makes the
// `X-Clerk-*` headers below safe to believe.

import "server-only";

import { auth } from "@clerk/nextjs/server";

import { developmentOrganizationId, singleDatabaseMode } from "@/lib/local-development";

// 127.0.0.1 avoids Node resolving "localhost" to ::1 first. The address is
// non-secret runtime configuration, so a local checkout can move the API off a
// port already used by another app without changing source.
const API_BASE = (process.env.CLIENT_API_BASE ?? "http://127.0.0.1:8000").replace(/\/+$/, "");

function apiUrl(path: string): string {
  return `${API_BASE}${path}`;
}

function internalToken(): string {
  const token = process.env.CLIENT_API_SECRET;
  // Thrown rather than sent empty: the backend would refuse it anyway, and
  // "CLIENT_API_SECRET is not set" says what to fix where a bare 401 would not.
  if (!token) throw new Error("CLIENT_API_SECRET is not set; cannot call the backend.");
  return token;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly path: string,
    message?: string,
  ) {
    super(message ?? `${path} failed: ${status}`);
    this.name = "ApiError";
  }
}

/** Raw call, no tenancy. Onboarding uses this — it runs before the organization
 *  has a database, so there is no organization to scope to yet. Everything else
 *  wants `scopedFetch`. */
export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(apiUrl(path), {
    cache: "no-store",
    ...init,
    headers: {
      ...(init?.headers ?? {}),
      "X-Internal-Token": internalToken(),
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
    },
  });
  if (!res.ok) throw new ApiError(res.status, path);
  return res.json() as Promise<T>;
}

/** Every case-data call goes through here, so no call site can forget tenancy.
 *
 *  Serving one organization's data to another is the failure this check prevents.
 *  The frontend fails closed: with no resolved
 *  organization, no request — except for the explicit local single-database
 *  development mode, which has one named synthetic organization. */
export async function scopedFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const { orgId, orgRole, userId } = await auth();
  // Local single-database mode deliberately has no Clerk organization to
  // provision. It is opt-in and only maps the signed-in local developer to the
  // one database configured by the backend. Production still requires Clerk's
  // organization id.
  const effectiveOrgId =
    orgId ??
    (singleDatabaseMode ? developmentOrganizationId : null);
  if (!effectiveOrgId) throw new ApiError(401, path, "No organization in session.");

  const res = await fetch(apiUrl(path), {
    cache: "no-store",
    ...init,
    headers: {
      ...(init?.headers ?? {}),
      "X-Internal-Token": internalToken(),
      // The organization the backend routes on. A header, not a path segment:
      // The database connection is scoped by this header, so an organization id
      // must never appear in a case-scoped URL.
      "X-Clerk-Organization-Id": effectiveOrgId,
      // Who is acting. Sent on every call rather than only on writes, because
      // the alternative is each write path remembering to add it — and the
      // schema does not treat this as optional: every human-authored table
      // carries `check ((by_entity = 'human') = (by_user_id is not null))`, so a
      // turn posted without it is rejected by Postgres, not stored anonymously.
      ...(userId ? { "X-Clerk-User-Id": userId } : {}),
      // Their role in that organization — `deps.require_admin`'s trust
      // boundary, same posture as the two headers above. Sent whenever Clerk
      // has one; most routes ignore it, and the ones that don't (case
      // deletion) already checked it before this call was ever made.
      ...(orgRole || singleDatabaseMode
        ? { "X-Clerk-Org-Role": orgRole ?? "org:admin" }
        : {}),
      // JSON unless the body is multipart. `FormData` must set its own
      // Content-Type, because the header has to carry the generated boundary —
      // overriding it with application/json makes the backend read the parts as
      // one unparseable blob.
      ...(init?.body && !(init.body instanceof FormData)
        ? { "Content-Type": "application/json" }
        : {}),
    },
  });
  if (!res.ok) throw new ApiError(res.status, path);
  // 204 (e.g. DELETE) has no body — `.json()` on an empty stream throws a
  // parse error, not a helpful one. `T` is `void`/`null` at every call site
  // that expects this status, so undefined is a legitimate `T`, not a lie.
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

/** Same server-only tenancy boundary for image bytes. PDF page and crop
 * previews are binary, so they cannot go through the JSON helper above. */
export async function scopedFetchBinary(path: string): Promise<ArrayBuffer> {
  const { orgId, orgRole, userId } = await auth();
  const effectiveOrgId = orgId ?? (singleDatabaseMode ? developmentOrganizationId : null);
  if (!effectiveOrgId) throw new ApiError(401, path, "No organization in session.");
  const res = await fetch(apiUrl(path), {
    cache: "no-store",
    headers: {
      "X-Internal-Token": internalToken(),
      "X-Clerk-Organization-Id": effectiveOrgId,
      ...(userId ? { "X-Clerk-User-Id": userId } : {}),
      ...(orgRole || singleDatabaseMode
        ? { "X-Clerk-Org-Role": orgRole ?? "org:admin" }
        : {}),
    },
  });
  if (!res.ok) throw new ApiError(res.status, path);
  return res.arrayBuffer();
}

/** For reads whose absence is a normal state rather than an error — a case with
 *  no session yet, a file that was never extracted. Returns null on 404 only;
 *  every other failure still throws. Showing a server error as an empty state
 *  would hide a failure. */
export async function scopedFetchOrNull<T>(path: string): Promise<T | null> {
  try {
    return await scopedFetch<T>(path);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  }
}
