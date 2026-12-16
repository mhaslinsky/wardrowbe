# Proposal

## Why

Wardrowbe stores three different things as "outfits": AI suggestions for a date, undated lookbook templates, and dated worn copies cloned from a template on every wear. On Mike's account that produced 169 outfits, 20 exact-duplicate pairs, 85 never-answered suggestions and one star rating in total, because the rating, the photo and the wear end up on different copies and stars are reachable only from History. Mike decided on Dec 15, 2026 to replace this with one outfit record, which makes the fork a hard fork for outfits, and on Dec 16 to port the upstream changes worth keeping first, while upstream code still lines up with the fork.

## What Changes

- Port selected upstream Wardrowbe changes before the rewrite: split a multi-garment photo into items, edit and re-analyse AI tags, uncropped item photos, an item's list of outfits, wardrobe export, single background removal, photo-job fixes, and nine new clothing types (leggings, camisole, bodysuit, sweatshirt, heels, flats, overalls, poncho, watch). A spike ruled on Dec 16 to take the new clothing types and skip upstream's "don't suggest in outfits" and layering changes. The ported behavior is upstream's; this change adds no spec for it beyond the new types' identity defaults.
- Ship two changes on today's model first: a Rate button on worn outfits wherever they show, and a laundry mode per clothing type. Then deploy sections 1 and 2 to CT107; that deploy starts the freeze.
- **BREAKING** One outfit record replaces suggestions, lookbook templates and worn copies. An outfit is its identity pieces, ride-along pieces, notes, one rating and a "never" flag.
- Outfit identity is set per clothing type by the user. By default tops, layers, suits, bottoms, legwear, full-body pieces and shoes count; socks, ties, belts, watches, other accessories and underwear ride along.
- Each wear is its own record with the exact items worn and an optional photo; laundry counts read from it. One wear per user per day stays, as today.
- Each AI suggestion is its own record linking an outfit to a date, with that day's weather, occasion, reasoning, AI call and status.
- Dismissing a suggestion is either "Not today" (that day only) or "Never" (the outfit).
- Re-suggestion follows rating bands: unrated or 4 to 5 stars eligible, 3 stars only as a fallback, 1 to 2 stars or "Never" excluded. Suggestions are never deleted automatically.
- The Outfits list defaults to worn, rated or saved outfits, with a "To rate" filter for unrated suggestions.
- **BREAKING** A one-time migration merges the existing outfits under the identity rule, moving every wear, photo, note, rating and AI call record, and lists conflicts for Mike. Deleting an item that was worn or rated in an outfit becomes archive-only.
- After the cutover, a laundry prompt asks Fresh or Needs wash for hand-marked clothing types when a wear is logged.

## Capabilities

### New Capabilities

- `outfits/outfit-record`: what an outfit is, how it is created, edited, rated and shown.
- `outfits/outfit-identity`: when two sets of pieces are the same outfit, and how the user sets which clothing types count.
- `outfits/wear-log`: recording, correcting and undoing wears, including Home Assistant's "Wore it", and how laundry reads them.
- `outfits/suggestions`: dated AI suggestions, their statuses, dismiss actions and which outfits may be suggested again.
- `outfits/outfit-migration`: moving the existing outfit data onto the new model without losing or double-counting anything.

### Modified Capabilities

None. The fork has no specs yet.

## Impact

- Backend: the `outfits`, `outfit_items`, `user_feedback`, `item_history` and `outfit_performances` tables; about 37 backend files that read outfits, including the recommendation, learning, wear, pairing, studio, inspiration, selfie, notification, considering-preview, trips, analytics, AI call query, item history and Home Assistant routes; `notifications`, `selfie_confirms`, `preview_feedback` and `trips.days` outfit references.
- Frontend: outfit page, Outfits list, History and day view, suggest page, Settings clothing-type grid.
- Agent tooling: the `wardrowbe` skill's suggest helper in the agent-config repository writes suggestions through the API and must move with the cutover.
- Operations: a deploy of sections 1 and 2, a learning baseline, a rehearsal on a restored dump, a write pause on CT107 at cutover (app, worker, image worker and Home Assistant), a 7-day soak before legacy code is removed, and a one-month learning comparison. CT107 is not redeployed between the first rewrite merge and the cutover.
- Upstream: after the cutover, upstream outfit code no longer merges into the fork.
