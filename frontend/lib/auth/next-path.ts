// `?next=` — where to send someone once the gate that stopped them is
// satisfied. Without it, a signed-in user bounced to `/organizations` (or
// `/select-organization`) mid-case landed on `/` afterwards and had lost
// their place.
//
// Shared by server gates and the client pages that finish the redirect, so it
// has no server-only imports.

/** Same-origin paths only. `//evil.com` and `/\evil.com` are protocol-relative
 *  to a browser, so "starts with /" alone is an open redirect. */
export function safeNext(value: string | string[] | null | undefined): string {
  const v = Array.isArray(value) ? value[0] : value;
  if (!v || !v.startsWith("/") || v.startsWith("//") || v.startsWith("/\\")) return "/";
  return v;
}

export function withNext(path: string, next: string): string {
  return next === "/" ? path : `${path}?next=${encodeURIComponent(next)}`;
}
