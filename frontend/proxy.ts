import { clerkMiddleware, createRouteMatcher } from "@clerk/nextjs/server";

// Everything is signed-in only except these. `/` is public because signed out
// it IS the landing page (`app/page.tsx` branches on the session). The webhook
// is public because Clerk, not a browser, calls it — it verifies Clerk's
// signature itself.
//
// Defence in depth, not the only check: every page still runs
// `requireReadyOrganization`, and every backend call goes through
// `scopedFetch`, which fails closed with no organization. This makes a page
// that forgets its gate redirect to sign-in rather than render.
const isPublicRoute = createRouteMatcher([
  "/",
  "/sign-in(.*)",
  "/sign-up(.*)",
  "/legal/terms(.*)",
  "/legal/privacy",
  "/api/webhooks(.*)",
]);

export default clerkMiddleware(
  async (auth, req) => {
    if (!isPublicRoute(req)) await auth.protect();
  },
  // Same pair as `ClerkProvider` in `app/layout.tsx`: `auth.protect()` would
  // otherwise redirect to Clerk's hosted Account Portal.
  { signInUrl: "/sign-in", signUpUrl: "/sign-up" },
);

export const config = {
  matcher: [
    // Skip Next.js internals and all static files, unless found in search params
    "/((?!_next|[^?]*\\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest)).*)",
    // Always run for Clerk's auto-proxy path
    "/__clerk/:path*",
    // Always run for API routes
    "/(api|trpc)(.*)",
  ],
};
