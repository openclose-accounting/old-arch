import type { NextConfig } from "next";

// No `/api/*` rewrite to FastAPI. There used to be one, and nothing in the
// browser used it — every backend call goes through `lib/api/*` on the server —
// but it made the backend reachable from the open internet through this origin,
// where it takes `X-Clerk-*` identity headers on trust. `lib/api/client.ts` is
// the only way to the backend now, and it is server-only.
const nextConfig: NextConfig = {};

export default nextConfig;
