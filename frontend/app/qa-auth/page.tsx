import { auth } from "@/lib/auth/session";

export default async function QaAuthPage() {
  const result = await auth();
  return <main>qa-auth:{result.userId ?? "signed-out"}</main>;
}
