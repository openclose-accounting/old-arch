import { redirect } from "next/navigation";
import { auth, currentUser } from "@clerk/nextjs/server";

import { OnboardingWizard } from "@/components/onboarding/onboarding-wizard";

import { getOnboardingStatus } from "./actions";

// Creating an organization, reached from `/select-organization`'s empty state.
// Two screens — organization, welcome — and the last one waits out the Neon
// project being provisioned (routing.md § Onboarding an organization). The
// human's name isn't asked here: Clerk already has it (from sign-up or an
// OAuth provider), and `startOnboarding` reads it directly at submit time.
export default async function OnboardingPage() {
  const { userId, orgId } = await auth();

  // Not signed in: there is nothing to onboard yet. Clerk's sign-in lives in the
  // header (see app/layout.tsx), so the root route is where to send them.
  if (!userId) redirect("/");

  // Already finished — don't let a bookmark re-run the wizard against a live
  // organization. `absent` and `failed` both fall through to the wizard, which
  // resumes rather than minting a second organization.
  if (orgId) {
    const status = await getOnboardingStatus(orgId);
    if (status.status === "ready") redirect("/");
  }

  const user = await currentUser();

  return <OnboardingWizard firstName={user?.firstName ?? ""} />;
}
