# Tasks

## 1. Upstream sync before the hard fork

Each port cherry-picks the upstream merge commit onto `deploy/home`, resolves conflicts toward the fork, keeps the 8 locale files in step and updates the user guide. Cherry-picked upstream lines count as reviewed upstream code, not hand-written lines, for the 800-line split (see config.yaml).

- [ ] 1.1 Port upstream #367: background removal runs once on the image worker
- [ ] 1.2 Port upstream #381 and the Dec 8 to 10 photo-job and archived-item fixes
- [ ] 1.3 Port upstream #302: split a photo of several garments into separate items
  Runs after 1.1 and 1.2; all three touch the image worker.
- [ ] 1.4 Port upstream #300: edit an item's AI tags and its second and third colours
- [ ] 1.5 Port upstream #301: re-analyse an item and replace the AI's earlier tags
- [ ] 1.6 Port upstream #394: show the whole item photo instead of cropping tall garments
- [ ] 1.7 Port upstream #384: list the outfits and pairings that use an item
- [ ] 1.8 Port upstream #346: export the wardrobe as an AI assistant skill or a catalogue
- [x] 1.9 Rule keep, adapt or skip on the overlapping upstream changes: new clothing types, "don't suggest in outfits", layering (spike, no PR)
  Ruled Dec 16 by Mike: take the new clothing types (task 1.10), skip "don't suggest in outfits" and the layering changes. Done: ruling recorded here and on the ticket.
- [ ] 1.10 Port upstream's new clothing types: leggings, camisole, bodysuit, sweatshirt, heels, flats, overalls, poncho, watch
  Sources: upstream bc1fe5e, with follow-ups fe41116, 36e181c, 30e9993, 5388267 and 617137f, and upstream #342. Roles: leggings legwear; camisole and sweatshirt base_top; bodysuit and overalls full_body; poncho outer_layer; heels and flats footwear; watch accessory. Runs after 1.4, 1.5 and 1.8, which touch the same vocabulary and locale files.

## 2. Ship on today's model

- [ ] 2.1 Rate a worn outfit from its own page and card, not only from History
- [ ] 2.2 Laundry mode per clothing type: count wears, or mark dirty by hand
  Spec: wear-log, "Laundry mode per clothing type". The Fresh or Needs wash prompt is task 4.11.
- [ ] 2.3 Deploy sections 1 and 2 to CT107 and confirm them live (ops, no PR)
  Done: CT107 runs a `deploy/home` commit that contains every section 1 and 2 PR, the app, worker and image worker are healthy, and Mike has checked one new upstream feature, the Rate button and laundry mode on the live site. This deploy starts the freeze: CT107 is not redeployed from the first section 3 merge until 4.7.

## 3. One outfit record: build (the hard fork)

Rewrite PRs merge to `deploy/home`; CT107 is not redeployed from the first section 3 merge until task 4.7. Every user-facing task updates docs/user-guide.md and all 8 locale files under frontend/messages in the same PR.

- [ ] 3.1 Record the learning baseline: distinct outfits rated, and the share of suggestion slates worn as suggested (ops, no PR)
  Measured over the freeze window, when CT107 runs sections 1 and 2 including the Rate button. Done: both numbers and the window's dates recorded on the ticket before 4.7 starts.
- [ ] 3.2 Add the new tables and columns in one additive Alembic revision: wears, suggestions (with sent, viewed and proposed pieces), photos, the old-to-new ID map, the wear link on item history, outfit rating, rated time, never-suggest, saved and identity key, and per-type identity settings (no data moved)
  No other section 3 task adds an Alembic revision; the identity constraint is 4.4.
- [ ] 3.3 Identity resolution for a set of pieces, and the per-type "counts toward the outfit" setting in Settings with role defaults and the new clothing types
- [ ] 3.4 Log, replace and undo wears on the new tables: exact items, the per-user day guard with its server-side retry key, skipping the day's other suggestions, and undo that keeps the rating and photos and still confirms washes
  Covers wear_service.py and undo_wear_service.py. Undo returns the linked suggestion and the day's skipped suggestions to suggested, keeps the rating, and keeps photos on the outfit.
- [ ] 3.5 Suggestion generation resolves each proposal to an outfit, writes a dated suggestion record with the full status set and live rule, applies the rating bands and never-suggest filter, and expires old suggestions nightly
  Status mapping and the live rule follow design Decision 5. Expiry: reads treat an unanswered past suggestion as expired; a nightly worker job writes the status.
- [ ] 3.6 Move Home Assistant's wore-today, today and item thumbnail routes onto wears and suggestions with their responses unchanged
  Covers backend/app/api/ha.py: POST wore-today keeps 200 with already_logged true on a logged day; GET today and the item thumbnail route show the outfit worn today, else the newest live suggestion.
- [ ] 3.7 "Not today" and "Never" dismiss actions, and swapping a piece on a suggestion before wearing it
- [ ] 3.8 Outfit API read model with wears, photos, notes, rating, suggested dates and similar outfits; rate, change or clear a rating with or without a wear
- [ ] 3.9 Freeze counting pieces after a wear or rating, with save as new
- [ ] 3.10 Outfit photos attach to wears or the outfit, and the selfie photo route in users.py authorizes on outfit photos
- [ ] 3.11 Item deletion: archive-only for items in a worn or rated outfit; hard delete re-keys or removes only unworn, unrated outfits
  Replaces the cascade from items to outfit pieces (outfit.py:173-175) with the rule in outfit-record, "Deleting an item never rewrites worn or rated outfits".
- [ ] 3.12 Learning reads ratings once per outfit, wears as a weaker positive and suggestion dismissals as weak signals, including the nightly learning job in workers/notifications.py
- [ ] 3.13 Move pairings and studio onto the outfit API
- [ ] 3.14 Move inspiration and external outfits, including the external suggestion endpoint, onto the outfit and suggestion APIs
- [ ] 3.15 Move selfie confirm and considering previews (considering.py) onto the outfit and wear APIs
- [ ] 3.16 Move notifications and the family feed onto the outfit and suggestion APIs
- [ ] 3.17 Analytics and the AI call query service read ratings, wears and suggestion statuses from the new tables
- [ ] 3.18 An item's wear history and its list of outfits (items.py and the 1.7 route) read wears and outfits
- [ ] 3.19 Trips plan days as suggestions on outfits, and deleting a trip never deletes a worn, rated or saved outfit
  Covers trip_service.py, including TripService.delete, which today deletes every unworn outfit on the trip.
- [ ] 3.20 Outfit page shows pieces, wears, photos, notes, rating, suggested dates and similar outfits, with Rate on the page
- [ ] 3.21 Rate control on every outfit card
- [ ] 3.22 Outfits list defaults to worn, rated or saved outfits, with a "To rate" filter
- [ ] 3.23 Day view uses "Not today", "Never", "I wore this" and swap on the new APIs
- [ ] 3.24 History reads wears and rates outfits on the new APIs
- [ ] 3.25 Suggest page uses "Not today", "Never" and "I wore this" on the new APIs
- [ ] 3.26 Changing which types count regroups the user's outfits from their wear records and reports merges and splits
  Follows design Decision 10: the split keeps the outfit's own data on the original; merges use the migration's rules.

## 4. Migration and cutover

Task 4.7 is an ops task Mike runs. Tasks 4.10 and 4.11 merge after it.

- [ ] 4.1 Migration script: merge engine, status mapping, field moves and same-day wear collapse in one transaction with SQL Core deletes, plus the dry run
  Follows design Decision 8. Never deletes an Outfit through the ORM (preview.py:122-125 would delete its selfie files). Undated inspiration and external outfits get no suggestion row.
- [ ] 4.2 Migration checks: laundry and per-wear invariants, file existence, rollback on failure, and the rerun marker
  Invariants: item_history row count; per item wear_count, wears_since_wash, clean_count, manually_needs_wash, needs_wash and last_worn_at; each old worn outfit's item rows on its wear; every old outfit ID mapped; no foreign outfit reference lost; every selfie and photo file on disk.
- [ ] 4.3 Migration ID map: re-point notifications, selfie confirms, preview feedback, item history, outfit performances and trip days, and redirect old outfit IDs
- [ ] 4.4 Unique (user, identity key) constraint as its own Alembic revision, applied at cutover after the migration
  Kept out of 3.2 so the constraint is applied only after duplicates are merged.
- [ ] 4.5 Move the agent-config `wardrowbe` skill's suggest helper to the new suggestion API (agent-config repository; approve but do not merge before cutover)
  The PR is reviewed and approved during section 3 but stays unmerged; 4.7 merges it, because the old API stays live until then.
- [ ] 4.6 Rehearse the cutover on a restored CT107 dump (ops, no PR)
  Restore the latest nightly dump to a scratch database, apply the schema revision, run the dry run, then the real migration, its checks and the constraint, and boot the new app against it. A failure becomes a fix in 4.1 to 4.4 and the rehearsal repeats. Done: one clean run on a dump no older than 2 days, with the conflict report reviewed by Mike.
- [ ] 4.7 Cutover on CT107 (ops, no PR)
  Mike runs it. Order: apply the 3.2 schema revision; stop the app, worker, image worker and Home Assistant calls; take a fresh pg_dump; run the migration; review its report; apply the 4.4 constraint; deploy; merge 4.5; resume. Recovery before resume: restore the dump and restart the last deployed commit. After resume: fix forward with the ID map; restore the dump only after exporting wears, ratings and suggestions written since resume. Done: CT107 on the new code with writes resumed, checks passing and the helper merged.
- [ ] 4.8 Soak: 7 days on the new model before legacy removal (ops, no PR)
  Done: 7 days after resume with no restore and no open migration defect, confirmed by Mike on the ticket.
- [ ] 4.9 Compare learning against the baseline one month after cutover (ops, no PR)
  Done: the 3.1 numbers measured again over the month after cutover and both sets recorded on the ticket.
- [ ] 4.10 Remove the old copy paths: lookbook cloning, worn copies, per-outfit feedback rows and the legacy outfit columns
  Starts only after the 4.8 soak.
- [ ] 4.11 After logging a wear, ask Fresh or Needs wash for each piece on a hand-marked clothing type

## Keel

```json keel
{
  "version": 1,
  "tasks": [
    {"task": "1.1", "ticket": "PER-1065", "noPr": null, "dependsOn": [], "complexity": "standard", "gate": "mutation"},
    {"task": "1.2", "ticket": "PER-1068", "noPr": null, "dependsOn": ["1.1"], "complexity": "standard", "gate": "mutation"},
    {"task": "1.3", "ticket": "PER-1060", "noPr": null, "dependsOn": ["1.1", "1.2"], "complexity": "standard", "gate": "mutation"},
    {"task": "1.4", "ticket": "PER-1061", "noPr": null, "dependsOn": [], "complexity": "standard", "gate": "mutation"},
    {"task": "1.5", "ticket": "PER-1067", "noPr": null, "dependsOn": ["1.4"], "complexity": "standard", "gate": "mutation"},
    {"task": "1.6", "ticket": "PER-1062", "noPr": null, "dependsOn": [], "complexity": "standard", "gate": "mutation"},
    {"task": "1.7", "ticket": "PER-1063", "noPr": null, "dependsOn": [], "complexity": "standard", "gate": "mutation"},
    {"task": "1.8", "ticket": "PER-1064", "noPr": null, "dependsOn": [], "complexity": "standard", "gate": "mutation"},
    {"task": "1.9", "ticket": "PER-1066", "noPr": "SPIKE", "dependsOn": [], "complexity": "judgment", "gate": "none"},
    {"task": "1.10", "ticket": "PER-1088", "noPr": null, "dependsOn": ["1.9", "1.4", "1.5", "1.8"], "complexity": "standard", "gate": "mutation"},
    {"task": "2.1", "ticket": "PER-1058", "noPr": null, "dependsOn": [], "complexity": "standard", "gate": "mutation"},
    {"task": "2.2", "ticket": "PER-1056", "noPr": null, "dependsOn": [], "complexity": "standard", "gate": "mutation"},
    {"task": "2.3", "ticket": null, "noPr": "OPS", "dependsOn": ["1.1", "1.2", "1.3", "1.4", "1.5", "1.6", "1.7", "1.8", "1.10", "2.1", "2.2"], "complexity": "standard", "gate": "none"},
    {"task": "3.1", "ticket": "PER-1069", "noPr": "OPS", "dependsOn": ["2.3"], "complexity": "standard", "gate": "none"},
    {"task": "3.2", "ticket": "PER-1070", "noPr": null, "dependsOn": ["2.2", "2.3"], "complexity": "judgment", "gate": "mutation"},
    {"task": "3.3", "ticket": "PER-1071", "noPr": null, "dependsOn": ["3.2"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.4", "ticket": "PER-1072", "noPr": null, "dependsOn": ["3.2"], "complexity": "judgment", "gate": "mutation"},
    {"task": "3.5", "ticket": "PER-1073", "noPr": null, "dependsOn": ["3.3"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.6", "ticket": null, "noPr": null, "dependsOn": ["3.4", "3.5"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.7", "ticket": "PER-1076", "noPr": null, "dependsOn": ["3.4", "3.5"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.8", "ticket": "PER-1074", "noPr": null, "dependsOn": ["3.3", "3.4"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.9", "ticket": null, "noPr": null, "dependsOn": ["3.8"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.10", "ticket": null, "noPr": null, "dependsOn": ["3.4", "3.8"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.11", "ticket": null, "noPr": null, "dependsOn": ["3.8"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.12", "ticket": "PER-1077", "noPr": null, "dependsOn": ["3.5", "3.7", "3.8"], "complexity": "judgment", "gate": "mutation"},
    {"task": "3.13", "ticket": "PER-1078", "noPr": null, "dependsOn": ["3.5", "3.8"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.14", "ticket": null, "noPr": null, "dependsOn": ["3.5", "3.7", "3.8"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.15", "ticket": "PER-1079", "noPr": null, "dependsOn": ["3.4", "3.8", "3.10"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.16", "ticket": null, "noPr": null, "dependsOn": ["3.5", "3.8"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.17", "ticket": null, "noPr": null, "dependsOn": ["3.5", "3.8"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.18", "ticket": null, "noPr": null, "dependsOn": ["3.4", "3.8"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.19", "ticket": null, "noPr": null, "dependsOn": ["3.4", "3.5", "3.8"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.20", "ticket": "PER-1080", "noPr": null, "dependsOn": ["3.8", "3.10"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.21", "ticket": null, "noPr": null, "dependsOn": ["3.8"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.22", "ticket": "PER-1081", "noPr": null, "dependsOn": ["3.8"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.23", "ticket": "PER-1083", "noPr": null, "dependsOn": ["3.7", "3.8"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.24", "ticket": null, "noPr": null, "dependsOn": ["3.7", "3.8"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.25", "ticket": null, "noPr": null, "dependsOn": ["3.7", "3.8"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.26", "ticket": "PER-1075", "noPr": null, "dependsOn": ["3.3", "3.4", "3.8", "3.10"], "complexity": "judgment", "gate": "mutation"},
    {"task": "4.1", "ticket": "PER-1082", "noPr": null, "dependsOn": ["3.5", "3.8", "3.10", "3.14"], "complexity": "judgment", "gate": "mutation"},
    {"task": "4.2", "ticket": null, "noPr": null, "dependsOn": ["4.1"], "complexity": "judgment", "gate": "mutation"},
    {"task": "4.3", "ticket": null, "noPr": null, "dependsOn": ["4.1"], "complexity": "standard", "gate": "mutation"},
    {"task": "4.4", "ticket": null, "noPr": null, "dependsOn": ["4.1"], "complexity": "mechanical", "gate": "mutation"},
    {"task": "4.5", "ticket": "PER-1084", "noPr": null, "dependsOn": ["3.14"], "complexity": "standard", "gate": "mutation"},
    {"task": "4.6", "ticket": "PER-1085", "noPr": "OPS", "dependsOn": ["3.2", "3.3", "3.4", "3.5", "3.6", "3.7", "3.8", "3.9", "3.10", "3.11", "3.12", "3.13", "3.14", "3.15", "3.16", "3.17", "3.18", "3.19", "3.20", "3.21", "3.22", "3.23", "3.24", "3.25", "3.26", "4.1", "4.2", "4.3", "4.4"], "complexity": "judgment", "gate": "none"},
    {"task": "4.7", "ticket": null, "noPr": "OPS", "dependsOn": ["3.1", "4.5", "4.6"], "complexity": "judgment", "gate": "none"},
    {"task": "4.8", "ticket": null, "noPr": "OPS", "dependsOn": ["4.7"], "complexity": "standard", "gate": "none"},
    {"task": "4.9", "ticket": null, "noPr": "OPS", "dependsOn": ["3.1", "4.7"], "complexity": "standard", "gate": "none"},
    {"task": "4.10", "ticket": "PER-1086", "noPr": null, "dependsOn": ["4.8"], "complexity": "judgment", "gate": "mutation"},
    {"task": "4.11", "ticket": "PER-1057", "noPr": null, "dependsOn": ["4.7"], "complexity": "standard", "gate": "mutation"}
  ]
}
```
