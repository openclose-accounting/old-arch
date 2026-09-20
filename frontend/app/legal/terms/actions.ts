"use server";

import { auth } from "@clerk/nextjs/server";
import { redirect } from "next/navigation";

import { acceptTerms } from "@/lib/api/legal";
import { safeNext } from "@/lib/auth/next-path";

export async function acceptCurrentTerms(next: string, formData: FormData): Promise<void> {
  if (formData.get("accept") !== "on") {
    throw new Error("You must confirm that you accept the current Terms of Use.");
  }

  const { userId } = await auth();
  if (!userId) redirect("/sign-in");

  // The server action sends no version or hash from the browser. The backend
  // validates and records its own current document constants.
  await acceptTerms();
  redirect(safeNext(next));
}
