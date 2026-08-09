import { clerkMiddleware } from "@clerk/nextjs/server";

// No `auth.protect()` here, deliberately: `agent-task.md`'s v1 hard constraint
// is "no auth". This makes Clerk available (`auth()`, `useUser()`) without
// gating any route yet. Add `async (auth) => { await auth.protect() }` once
// routing.md's user/case scoping is actually wired to the API — flipping it on
// before that locks out the case list with nothing built to let anyone back in.
export default clerkMiddleware();

export const config = {
  matcher: [
    "/((?!_next|[^?]*\\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest)).*)",
    "/(api|trpc)(.*)",
    "/__clerk/(.*)",
  ],
};
