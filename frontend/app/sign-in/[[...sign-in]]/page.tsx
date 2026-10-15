import { SignIn } from "@clerk/nextjs";
import { redirect } from "next/navigation";
import { localMode } from "@/lib/local-development";

// Also the landing page for an organization invitation.
//
// Clerk appends `__clerk_ticket` and `__clerk_status` to whatever URL an
// invitation redirects to, and redeeming that ticket is what turns the
// invitation into a membership. `<SignIn />` reads both and handles either
// case — an existing account signs in with the ticket, a new one is routed to
// sign-up with it — which is why `inviteMember` points invitations HERE rather
// than at an app page. See the note there.
//
// `fallbackRedirectUrl`, not `forceRedirectUrl`: after the ticket is redeemed
// the membership exists but is not necessarily the session's active
// organization, and a brand-new invitee has never had one.
// `/select-organization` resolves every version of that — one membership
// activates silently, several ask. An invitation link carries no
// `redirect_url`, so the fallback is what it gets. `force` would have applied
// to every sign-in including the ones carrying a `redirect_url`, which is how
// someone bounced here from `/settings` stops being sent back to `/settings`.
export default function SignInPage() {
  if (localMode) redirect("/");
  return (
    <main className="flex flex-1 items-center justify-center p-8">
      <SignIn fallbackRedirectUrl="/select-organization" />
    </main>
  );
}
