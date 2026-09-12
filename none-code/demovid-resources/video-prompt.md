# Going Concern AI — 40s Demo Video Prompt (for a Claude Code build session)

Build a 40-second product demo video for Going Concern AI, an AI accounting
copilot. Build it as code with Remotion (React + TypeScript), rendered to
MP4 via the Remotion CLI, so every element — timing, motion, text, layout —
is programmatic and re-renderable.

## Folder layout
This doc lives in `~/Code/tax/none-code/demovid-resources/`, which also
holds the video-specific assets (the generated intro clip, file samples,
recon screenshot — see "Assets" below). The general brand assets it
references live one level up, in `~/Code/tax/none-code/`:
`app-logo/`, `design-token/`, `other-acc-software-logos/`.

## Assets
- Design tokens (canonical): `../design-token/design-tokens copy.json`
- Logo, dark backgrounds: `../app-logo/goingconcernai-whitetext-blackbg.png`
- Logo, light backgrounds: `../app-logo/goingconcernai-blacktext-whitebg.png`
- Logo, vector (black fill — recolor the `<path>` fill to match theme if
  used directly in code instead of the PNG lockups): `../app-logo/going-concern-logo.svg`
- Accounting software logos (transparent bg), `../other-acc-software-logos/`:
  `quickbooks-transbg.png`, `xero-transbg.png`, `wave-transbg.png`,
  `zoho-transbg.png`, `freshbooks-transbg.png`, `sqlacc-transbg.png`,
  `bukku-transbg.png` — feature all 7, or trim to the 4-5 most globally
  recognizable (QuickBooks, Xero, Wave, Zoho, FreshBooks) if a row on
  screen gets crowded.
- **Still pending** (will be dropped into this `demovid-resources/` folder
  before final render):
  - `mug-spill.mp4` — the photorealistic mug/hardware clip, generated
    separately (see `intro-clip-generation-prompt.md` in this same
    folder). Build the intro's timing around a placeholder solid-color
    clip of the same length until it arrives.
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
  `oklch(0.269 0 0)`, borders `oklch(1 0 0 / 10%)`.
- Radius: 10px base; cards/panels at radius-xl (14px), buttons at
  radius-lg (10px).
- Shadow: floating cards/panels use shadow-md (`0 4px 20px oklch(0 0 0/45%)`).

## Format
- Duration: exactly 40.0 seconds, 30fps.
- Resolution: 1920x1080, 16:9 (standard YouTube).
- Output: `.mp4` (H.264) + the Remotion project source.
- No voiceover — on-screen text/captions only, timed tightly to the beats
  below; leave room for background music underneath.

## Scenes
(hard cut or quick crossfade between each; ease everything, nothing moves
linearly)

**1. 0:00–0:05 — INTRO**
- a. 0:00–0:02.5 — Play `mug-spill.mp4` (real footage, trimmed/retimed to
  fit). As the hardware settles at the end of the clip, overlay the text
  "These are your clients' files. Messy." (Ubuntu bold, white, lower
  third, quick fade/slide in — timed to land right as the spill stops
  moving).
- b. 0:02.5–0:03.5 — Cut from the live-action footage into the app's dark
  brand background (use a quick desaturate + crossfade, or a fast wipe in
  the primary green, so the jump from photorealistic to flat UI reads as
  intentional rather than jarring). Text: "We got you."
- c. 0:03.5–0:05 — Logo reveal (whitetext-blackbg lockup, on the dark
  background).

**2. 0:05–0:09 — PRODUCT DEFINITION (the core promise, stated once, plainly,
before the feature walkthrough)**
- a. 0:05–0:07 — Text: "We help you go from this—" while the
  messy-spreadsheet and invoice/receipt placeholders appear in a jittery,
  scattered stack (echo the intro's chaos visually).
- b. 0:07–0:09 — Quick wipe/transition (primary green) to: text "—to
  this." while a clean summary card of posted transactions appears,
  showing the connected accounting-software logos and a primary-green
  "Posted" checkmark badge.

**3. 0:09–0:15 — DATA FEED**
- a. Row of the accounting-software logos animating in with a small
  "connected" pulse/check each.
- b. The messy-spreadsheet and invoice placeholders drag-and-drop into an
  upload zone styled per the tokens above.

**4. 0:15–0:24 — RECONCILE & THINK WITH YOU**
- a. A reconciliation table (mono numbers) where two matching rows
  animate together and snap-confirm with a primary-green checkmark. Base
  this on the real recon screenshot once provided; for now build a
  plausible mock table from the tokens.
- b. AI commentary callout, Newsreader italic: "This $4,200 charge
  matches an unrecorded Stripe payout from March 14."
- c. A suggested-question chip: "Should this $1,150 transfer be marked as
  an owner draw or a reimbursable expense?"

**5. 0:24–0:31 — CAN I TRUST IT**
- a. Large animated stat "90%" with subtext "of transactions reconcile
  automatically — no AI needed."
- b. A transaction row with two badge states side by side: "Done by: AI"
  (neutral badge) and "Needs your review" with Accept/Decline buttons
  (Accept = primary green, Decline = outline/muted).
- c. "AI doesn't decide, you do."

**6. 0:31–0:35 — CATEGORIZE TOGETHER**
Transaction rows animate into grouped categories: Payroll, Software &
SaaS, Travel & Meals, Bank Fees. Multi-select → one-click categorize
motion.

**7. 0:35–0:40 — POST**
Reviewed-transactions summary card; cursor moves to a primary-colored
button reading exactly "Post to QuickBooks" → click → success check → end
card with the logo and "Book a Demo to Join Our Beta."

## Audio
No voiceover. Background music: clean, minimal corporate/tech underscore,
~90–100 BPM, soft pulsing synth + light percussion, builds slightly under
the "Can I Trust It" section, resolves calmly on the closing CTA — source
or generate a specific royalty-free track matching this brief (e.g. via
Epidemic Sound/Artlist/YouTube Audio Library, or an AI music tool). Light
UI sound effects layered on top: a soft, more physical thud/scatter sound
under the mug-spill clip, then a whoosh on scene transitions (including
the Product Definition wipe), a gentle click on button presses, and a
soft chime on the reconciliation match and on the final "Post" success —
source a small free UI/foley SFX pack.

Favor recreating UI elements in code (crisp, animatable, on-brand) over
raw screenshot crops; use the real recon screenshot only once provided,
as reference/background texture.
