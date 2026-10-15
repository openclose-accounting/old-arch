import { clerkMiddleware } from "@clerk/nextjs/server";
import { NextResponse, type NextRequest, type NextFetchEvent } from "next/server";
import { localMode, loopbackHosts } from "@/lib/local-development";

// Next 16 calls request middleware "proxy". Keep this handler deliberately
// minimal: it establishes Clerk's request context, while protected pages and
// server actions own their resource-level authorization checks.
const hostedProxy = clerkMiddleware();
export default function proxy(request: NextRequest, event: NextFetchEvent) {
  if (localMode) {
    if (!loopbackHosts.has(request.nextUrl.hostname)) return new NextResponse("Local mode requires loopback access.", { status: 403 });
    if (request.nextUrl.pathname.startsWith("/api/webhooks/clerk")) return new NextResponse(null, { status: 404 });
    return NextResponse.next();
  }
  return hostedProxy(request, event);
}

export const config = {
  matcher: [
    "/((?!_next|[^?]*\\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest)).*)",
    "/__clerk/(.*)",
    "/(api|trpc)(.*)",
  ],
};
