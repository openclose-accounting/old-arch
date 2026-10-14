/** Server-only FastAPI boundary. Resource modules own routes; calls carry the
 * internal token and resolved organization context. */

import "server-only";

import { auth } from "@/lib/auth/session";

import { developmentOrganizationId, singleDatabaseMode } from "@/lib/local-development";

// Keep the API address configurable for local port conflicts.
const API_BASE = (process.env.CLIENT_API_BASE ?? "http://127.0.0.1:8000").replace(/\/+$/, "");

function apiUrl(path: string): string {
  return `${API_BASE}${path}`;
}

function internalToken(): string {
  const token = process.env.CLIENT_API_SECRET;
  // Fail before making a request with an empty internal token.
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

/** Call an onboarding route before an organization database exists. */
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

/** Call a case route with the resolved organization and actor context. */
export async function scopedFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const { orgId, orgRole, userId } = await auth();
  // Local mode uses its configured synthetic organization; hosted mode requires Clerk.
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
      // Tenant scope stays in a trusted header, not the case URL.
      "X-Clerk-Organization-Id": effectiveOrgId,
      // Preserve actor attribution for human-authored records.
      ...(userId ? { "X-Clerk-User-Id": userId } : {}),
      // Admin-only routes verify this role again in the backend.
      ...(orgRole || singleDatabaseMode
        ? { "X-Clerk-Org-Role": orgRole ?? "org:admin" }
        : {}),
      // Let fetch add the multipart boundary for FormData bodies.
      ...(init?.body && !(init.body instanceof FormData)
        ? { "Content-Type": "application/json" }
        : {}),
    },
  });
  if (!res.ok) throw new ApiError(res.status, path);
  // A 204 response has no JSON body.
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

/** Fetch source previews as binary data with the same tenant checks. */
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

/** Return null for an expected 404; preserve all other API errors. */
export async function scopedFetchOrNull<T>(path: string): Promise<T | null> {
  try {
    return await scopedFetch<T>(path);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  }
}
