# OpenClose — 40s Demo Video Prompt (for a Claude Code build session)

Build a ~40-44 second product demo video for OpenClose, an AI accounting
copilot. Build it as code with Remotion (React + TypeScript),
rendered to MP4 via the Remotion CLI, so every element — timing, motion,
text, layout — is programmatic and re-renderable. The first 40 seconds hit
every required beat; the closing CTA card is allowed to run past 0:40 so
it has room to breathe rather than being crammed into the 40s mark (see
Scene 7).

## Folder layout
This doc lives in `~/Code/tax/none-code/demovid-resources/`, which also
holds the video-specific assets (file samples, recon screenshot — see
"Assets" below). The general brand assets it references live one level
up, in `~/Code/tax/none-code/`: `app-logo/`, `design-token/`,
`other-acc-software-logos/`.

## Assets
- Design tokens (canonical): `../design-token/design-tokens copy.json`
- **Two distinct brand marks — use the right one in the right place:**
  - **OpenClose logo** (the product mark) — use this EVERYWHERE in the
    video except the very final frame: the Product Definition corner
    mark (Scene 1), and any other general branding moment.
    - Dark backgrounds: `../app-logo/openclose-whitetext-blackbg.png`
    - Light backgrounds: `../app-logo/openclose-blacktext-whitebg.png`
    - Vector (black fill — recolor the `<path>` fill to match theme if
      used directly in code): `../app-logo/openclose-logo.svg`
  - **openclose.sh link mark** — use ONLY for the very last frame of the
    video, Scene 7d (the final closing shot after the CTA text). Only a
    light-background lockup exists for this one
    (`../app-logo/openclosesh-link-blacktext-whitebg.png`, black-on-
    white — won't work on this video's dark background), so for Scene 7d
    recolor the vector's fill to white instead:
    `../app-logo/openclosesh-link.svg`
- Accounting software logos (transparent bg), `../other-acc-software-logos/`:
  `quickbooks-transbg.png`, `xero-transbg.png`, `wave-transbg.png`,
  `zoho-transbg.png`, `freshbooks-transbg.png`, `sqlacc-transbg.png`,
  `bukku-transbg.png` — feature all 7, or trim to the 4-5 most globally
  recognizable (QuickBooks, Xero, Wave, Zoho, FreshBooks) if a row on
  screen gets crowded.
- **Still pending** (will be dropped into this `demovid-resources/` folder
  before final render):
  - A messy-spreadsheet file sample and an invoice/receipt file sample —
    used in the Product Definition beat and again in Data Feed.
  - A screenshot of the real reconciliation UI — used in Scene 4. Until
    it arrives, build a plausible mock recon table from the design tokens.

## Brand / design system
Read `../design-token/design-tokens copy.json` directly rather than
hardcoding values — but for reference:
- Fonts: Ubuntu (400/500/700) for all UI text and headings. Newsreader
  (400/600/700) reserved for the AI's own "voice" — its narrated insights
  and suggested questions — set in italic serif to visually separate
  "the AI talking" from "the product UI." Geist Mono for all numbers,
  transaction amounts, and account codes. Load via:
  `https://fonts.googleapis.com/css2?family=Ubuntu:wght@400;500;700&family=Newsreader:ital,wght@0,400;0,600;0,700&family=Geist+Mono:wght@400;500;600&display=swap`
- Color: dark theme throughout — background `oklch(0.145 0 0)`, foreground
  `oklch(0.985 0 0)`, card `oklch(0.205 0 0)`. Brand accent/primary
  `#9fce85` on `#171717` (fixed in both modes) for every
  "positive/AI-confirmed" state — checkmarks, matched reconciliation rows,
  the posted/success badges, the final Post button. Muted surfaces
  `oklch(0.269 0 0)`, borders `oklch(1 0 0 / 10%)`, muted-foreground
  `oklch(0.708 0 0)` (dark mode) for inactive/gray text.
- Radius: 10px base; cards/panels at radius-xl (14px), buttons at
  radius-lg (10px).
- Shadow: floating cards/panels use shadow-md (`0 4px 20px oklch(0 0 0/45%)`).

## Format
- Duration: ~40-44 seconds total, 30fps. Scenes 1-6 (through the end of
  Categorize) hit their marks at exactly 0:35, unchanged from earlier
  drafts. Scene 7 (Post) is the only place allowed to extend past 0:40 —
  see its breakdown below.
- Resolution: 1920x1080, 16:9 (standard YouTube).
- Output: `.mp4` (H.264) + the Remotion project source.
- No voiceover — on-screen text/captions only, timed tightly to the beats
  below; leave room for background music underneath.

## Persistent table of contents
From the moment Scene 2 ("Here's How") finishes minimizing (~0:12) through
the end of Scene 6 (Post) — fading out just before the final CTA end-card
— keep a slim vertical list docked in the corner of the frame (the same
corner and size the Scene 2 list shrinks into; see that scene below, since
its minimize animation is what puts the list there in the first place,
not a separate fade-in):

1. Connect your data
2. Reconcile & think it through
3. Review together
4. Categorize in bulk
5. Post when you're ready

All five labels stay visible the whole time. Whichever item corresponds to
the scene currently playing is set in `foreground` (white); the other four
stay in `muted-foreground` (gray). As the video cuts from one scene to the
next, the previous item fades from white to gray and the new one fades
from gray to white — a simple color crossfade, no other motion needed.

## Scenes
(hard cut or quick crossfade between each unless noted otherwise; ease
everything, nothing moves linearly)

**1. 0:00–0:09 — PRODUCT DEFINITION** (states the problem plainly, then
delivers the core promise, all in one continuous opening scene — no
live-action cold open, no separate intro beat. This is also where the
OpenClose logo first appears, not as a separate reveal beat but as a
small persistent mark that stays on screen once it enters)
- a. 0:00–0:02.5 — Open directly on the app's dark brand background with
  the messy-spreadsheet file sample itself already on screen — a real
  (if mocked) messy Excel sheet, slightly askew/jittery, inconsistent
  formatting, the works. Text over it: "Your clients have messy data."
  (Ubuntu bold, white), a quick confident fade/scale in right at the
  very start of the video, then held briefly. The instant it appears,
  play the recurring click SFX (see Audio below) — this is also where
  the background music begins. No logo yet.
- b. 0:02.5–0:05.5 — That same spreadsheet keeps moving/traveling
  (continuous from beat a, not a fresh appearance) as the other messy
  file placeholders — the invoice/receipt sample, plus any other
  messy-file stand-ins — animate into view around it, building into one
  jittery, scattered stack of "a bunch of files." Text updates to: "We
  help you go from this—". The logo enters here, small and steady in a
  corner (e.g. bottom-left bug) — its first appearance in the video.
- c. 0:05.5–0:09 — Quick wipe/transition (primary green) to: text "—to
  this." while a clean summary card of posted transactions appears,
  showing the connected accounting-software logos and a primary-green
  "Posted" checkmark badge. The logo stays in the same corner placement
  straight through the wipe — continuous, not re-revealed — tying the
  "from this, to this" promise directly to the brand. Keep this whole
  scene simple and quick — it's a problem statement and a promise, not a
  feature explanation; the "how" comes next.

**2. 0:09–0:12 — HERE'S HOW (a transition scene: this list minimizing
down into a corner IS the cut into Data Feed — not a hard cut followed
separately by a list appearing)**
- a. 0:09–0:10.5 — Full-screen (or large, centered) reveal of the 5-item
  list on the dark background, all in `foreground` white, evenly spaced,
  Ubuntu:
  1. Connect your data
  2. Reconcile & think it through
  3. Review together
  4. Categorize in bulk
  5. Post when you're ready
  Item 1 already reads as slightly emphasized (e.g. a small primary-green
  marker beside it), previewing that it's about to become the active one.
- b. 0:10.5–0:12 — The whole list shrinks and slides from full-screen down
  into its small corner position — the exact position and size it holds
  for the rest of the video as the persistent table of contents. As it
  shrinks, the screen space it vacates reveals Data Feed already playing
  underneath it (the accounting-software logos animating in) — the
  minimize motion itself is the transition, so there is no separate hard
  cut between this scene and Data Feed. By the moment the list finishes
  settling into the corner, item 1 ("Connect your data") is white/active,
  items 2-5 are gray, and Data Feed is fully visible and already
  underway.

**3. 0:12–0:17 — DATA FEED** (TOC item 1 active: "Connect your data") —
sequential, not simultaneous: a plays fully, then cuts/transitions to b.
- a. 0:12–0:14.5 — Text: "Connect your apps." Row of the
  accounting-software logos animating in one after another, each with a
  small "connected" pulse/check.
- b. 0:14.5–0:17 — Text: "Upload messy files." Cut to the upload
  interaction: the messy-spreadsheet and invoice placeholders drag-and-
  drop into an upload zone styled per the tokens above.

**4. 0:17–0:25 — RECONCILE & THINK WITH YOU** (TOC item 2 active:
"Reconcile & think it through")
Show the OpenClose app itself, full-screen — no browser chrome, no
overlay/panel framing, just the product's own dashboard UI, styled per
the design tokens:
- a. A reconciliation table (mono numbers) where two matching rows
  animate together and snap-confirm with a primary-green checkmark. Base
  this on the real recon screenshot once provided; for now build a
  plausible mock table from the tokens.
- b. AI commentary appears, Newsreader italic: "This $4,200 charge
  matches an unrecorded Stripe payout from March 14."
- c. A suggested-question chip appears: "Should this $1,150 transfer be
  marked as an owner draw or a reimbursable expense?" 

**5. 0:25–0:31 — CAN I TRUST IT** (TOC item 3 active: "Review together")
- a. Large animated stat "90%" with subtext "of transactions reconciled
  WITHOUT AI" — shorter than earlier drafts, and "WITHOUT AI" is set in
  caps and called out with its own emphasis beat: a brief scale-up/zoom
  pulse on just those two words plus a quick primary-green highlight
  (e.g. a highlight bar or wash sweeping under them) timed a beat after
  the "90%" lands, so the eye is guided straight to "WITHOUT AI"
- b. Show a full table of many transaction rows (10-15), not a single
  row — a single row reads as "review these one by one," which undercuts
  the whole point of this scene. Most rows (~90%) carry a quiet "Done by:
  AI" badge and need no action. The remaining ~10% are visually grouped
  together as one bundled cluster labeled "Needs your review" (e.g. a
  bracket, a subtle card-within-the-table, or a colored rail along that
  block of rows) rather than scattered individually through the list.
  Resolve that whole cluster with a single bulk action — one
  Accept-all/Decline-all control (or a "Review 3 flagged" button) that
  handles the group at once (Accept = primary green, Decline =
  outline/muted) — so the takeaway is "review happens in one small
  batch," never "review every transaction one at a time."
- c. "AI doesn't decide, you do."

**6. 0:31–0:35 — CATEGORIZE TOGETHER** (TOC item 4 active: "Categorize in
bulk")
Transaction rows animate into grouped categories: Payroll, Software &
SaaS, Travel & Meals, Bank Fees. Multi-select → one-click categorize
motion.

**7. 0:35–0:44 (9s, extended) — POST** (TOC item 5 active: "Post when
you're ready" until 0:40, then the TOC fades out as the closing card
begins)
- a. 0:35–0:37.5 — A reviewed-transactions summary card appears: a clean
  recap of what's about to be posted (e.g. "42 transactions reviewed —
  $18,430 total"), reinforcing that everything has already been handled,
  not just about to be.
- b. 0:37.5–0:40 — The cursor moves deliberately to a primary-colored
  button reading exactly "Post to QuickBooks" and clicks it (this click
  triggers the recurring click SFX — see Audio below). A clear success
  confirmation follows — a checkmark and a brief clean pulse of primary
  green across the card — so the "posted" moment reads as satisfying, not
  rushed.
- c. 0:40–0:42.5 — Cut (with the recurring click SFX) to the CTA text
  card and hold: "Book a Demo" in Ubuntu bold,
  comfortably sized and centered on the dark background. No logo yet —
  this beat is the text alone.
- d. 0:42.5–0:44 — Cut (with the recurring click SFX again) to the final
  closing frame: NOT the OpenClose logo used everywhere else in this
  video — here, use the openclose.sh link mark instead (recolor
  `openclosesh-link.svg`'s fill to white for this dark background), held
  alone to end the video. This is the one place in the video allowed to
  just sit still — no motion needed beyond the cut in and a gentle hold —
  since it's the last thing viewers see. The table of contents is gone by
  this point.

## Audio
No voiceover.

- 0:00 (the instant the video opens and "Your clients give you messy
  data." appears): one clean, satisfying UI click sound. Pick one
  specific click sound and reuse that exact same sound everywhere it's
  called for below — it becomes a small recurring motif, not a generic
  SFX category.
- Immediately after that click, the background music begins and runs
  underneath everything from here to the end: minimal, low-key
  corporate/tech underscore — noticeably not loud, more "vibe" than
  hook, energetic enough to carry momentum but never busy or attention-
  grabbing enough to compete with on-screen text. ~90–100 BPM, soft
  pulsing synth + light percussion. Builds slightly under "Can I Trust
  It" (Scene 5), settles calmly under the closing CTA (Scene 7c/7d).
  Source or generate a specific royalty-free track matching this brief
  (e.g. via Epidemic Sound/Artlist/YouTube Audio Library, or an AI music
  tool).
- The same recurring click sound from 0:00 plays again three more times,
  each tightly synced to the visual: the instant "Post to QuickBooks" is
  clicked (Scene 7b), the cut from 7b into the CTA text card (7c), and
  the cut from 7c into the final logo close (7d).
- Other light UI/foley SFX ride under/alongside the music bed without
  replacing it: a whoosh on scene transitions generally, a distinct
  whoosh/swoop on the Here's How list's minimize-into-corner move, and a
  soft chime on the reconciliation match in Scene 4. Source a small free
  UI/foley pack for these, plus the one click sound used as the
  recurring motif.

Favor recreating UI elements in code (crisp, animatable, on-brand) over
raw screenshot crops; use the real recon screenshot only once provided,
as reference/background texture.
