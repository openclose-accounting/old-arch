import { redirect } from "next/navigation";

// `/settings` is not a page of its own — the section always opens on the one
// screen everybody can see. A nav with nothing selected is the alternative, and
// it reads as a page that failed to load.
export default function SettingsIndex() {
  redirect("/settings/profile");
}
