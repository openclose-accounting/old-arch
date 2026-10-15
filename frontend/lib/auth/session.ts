import "server-only";

import { auth as clerkAuth } from "@clerk/nextjs/server";
import { developmentOrganizationId, localMode, localUserId } from "@/lib/local-development";

export async function auth() {
  if (localMode) return { userId: localUserId, orgId: developmentOrganizationId, orgRole: "org:admin" };
  return clerkAuth();
}
