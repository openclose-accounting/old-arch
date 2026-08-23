"use server";

import * as onboardingApi from "@/lib/api/onboarding";
import type { OnboardingStatus } from "@/lib/types";

/** A server action wrapping the same call server components make directly. The
 *  waiting screen is a client component, and `lib/api/client.ts` pulls in
 *  `@clerk/nextjs/server` — importing it into the browser bundle would not build. */
export async function getOnboardingStatus(
  clerkOrganizationId: string,
): Promise<OnboardingStatus> {
  return onboardingApi.getOnboardingStatus(clerkOrganizationId);
}
