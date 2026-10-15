import { auth } from "@clerk/nextjs/server";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { localMode } from "@/lib/local-development";

import SelectOrganization from "./select-organization-client";

function OneMoment() {
  return (
    <main className="mx-auto flex w-full max-w-md flex-1 flex-col items-center justify-center gap-4 p-8 text-center">
      <p className="text-sm text-muted-foreground">One moment…</p>
    </main>
  );
}

export default async function SelectOrganizationPage() {
  if (localMode) redirect("/");
  const { userId } = await auth();
  if (!userId) redirect("/sign-in");

  return (
    <Suspense fallback={<OneMoment />}>
      <SelectOrganization />
    </Suspense>
  );
}
