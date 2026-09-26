import { clerkMiddleware } from "@clerk/nextjs/server";

// Next 16 calls request middleware "proxy". Keep this handler deliberately
// minimal: it establishes Clerk's request context, while protected pages and
// server actions own their resource-level authorization checks.
export default clerkMiddleware();

export const config = {
  matcher: [
    "/((?!_next|[^?]*\\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest)).*)",
    "/__clerk/(.*)",
    "/(api|trpc)(.*)",
  ],
};
