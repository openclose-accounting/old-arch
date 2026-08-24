import Link from "next/link";
import type { ComponentProps } from "react";

// A link that changes the workspace's URL PARAMS — which pane is open, which
// file or session is selected, which overlay is up — as opposed to one that
// goes somewhere else.
//
// The whole difference from `next/link` is `replace`, and it is the whole
// point. Every sub-surface here is a search param (`lib/url.ts`), so a plain
// `<Link>` pushes a history entry for each toggle: open the nav, pick a chat,
// select a file, open a recon sheet, and that is four entries deep before the
// user has gone anywhere. Pressing Back then walks backwards through pane
// states one at a time instead of leaving the case, which is not what Back
// means to anyone — from a case, Back should return to the case list.
//
// So: entering a case is a push (a real route change, `/case/<id>`), and
// everything the user does INSIDE it replaces. History holds one entry for
// the case, and Back leaves it.
//
// This exists as a component rather than `replace` written at each of the ~20
// call sites for the reason any shared default exists: the next param link
// someone adds gets the behaviour without having to know about it, and the
// reasoning lives in one place instead of being re-derived from a bare prop.
// The overlays are unaffected — a sheet has its own close control
// (`detail-sheet.tsx`), so Back was never how it was meant to be dismissed.
export function ParamLink(props: ComponentProps<typeof Link>) {
  return <Link {...props} replace />;
}
