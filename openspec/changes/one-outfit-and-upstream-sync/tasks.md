# Tasks

## 1. Upstream sync before the hard fork

Each port cherry-picks the upstream merge commit onto `deploy/home`, resolves conflicts toward the fork, keeps the 8 locale files in step and updates the user guide. Cherry-picked upstream lines count as reviewed upstream code, not hand-written lines, for the 800-line split (see config.yaml).

- [x] 1.1 Port upstream #367: background removal runs once on the image worker (PR #146, merge 8441cf5)
- [x] 1.2 Port upstream #381 and the Dec 8 to 10 photo-job and archived-item fixes (PR #150, merge 34aa5a6)
- [x] 1.3 Port upstream #302: split a photo of several garments into separate items (PR #151, merge 6531192)
  Runs after 1.2 (and so 1.1); all three touch the image worker.
- [x] 1.4 Port upstream #300: edit an item's AI tags and its second and third colours (PR #147, merge f23beb2)
- [x] 1.5 Port upstream #301: re-analyse an item and replace the AI's earlier tags (PR #149, merge c600f24)
- [x] 1.6 Port upstream #394: show the whole item photo instead of cropping tall garments (PR #148, merge 1cfe832)
- [x] 1.7 Port upstream #384: list the outfits and pairings that use an item (PR #145, merge ca56946)
- [x] 1.8 Port upstream #346: export the wardrobe as an AI assistant skill or a catalogue (PR #144, merge d41bfb9)
- [x] 1.9 Rule keep, adapt or skip on the overlapping upstream changes: new clothing types, "don't suggest in outfits", layering (spike, no PR)
  Ruled Dec 16 by Mike: take the new clothing types (task 1.10), skip "don't suggest in outfits" and the layering changes. Done: ruling recorded here and on the ticket.
- [x] 1.10 Port upstream's new clothing types: leggings, camisole, bodysuit, sweatshirt, heels, flats, overalls, poncho, watch (PR #152, merge 7c754b6)
  Sources: upstream bc1fe5e, with follow-ups fe41116, 36e181c, 30e9993, 5388267 and 617137f, and upstream #342. Adapts upstream's roles to the fork vocabulary: leggings and overalls bottom; camisole, bodysuit and sweatshirt base_top; poncho outer_layer; heels and flats footwear; watch accessory. Runs after 1.4, 1.5 and 1.8, which touch the same vocabulary and locale files.

## 2. Ship on today's model

Tasks 2.1 and 2.2 update docs/user-guide.md and all 8 locale files under frontend/messages in the same PR.

- [x] 2.1 Rate a worn outfit from its own page and card, not only from History (PR #142, merge e345d08)
- [x] 2.2 Laundry mode per clothing type: count wears, or mark dirty by hand (PR #143, merge 2eb80e0)
  Spec: wear-log, "Laundry mode per clothing type". The Fresh or Needs wash prompt is task 4.16.
- [x] 2.3 Deploy sections 1 and 2 to CT107 and confirm them live (ops, no PR) (WAR-31 done in Linear, no PR)
  Done: CT107 runs a `deploy/home` commit that contains every section 1 and 2 PR, the app, worker and image worker are healthy, and Mike has checked one new upstream feature, the Rate button and laundry mode on the live site. This deploy starts the freeze: CT107 is not redeployed from the first section 3 merge until 4.11.

## 3. One outfit record: build (the hard fork)

Rewrite PRs merge to `deploy/home`; CT107 is not redeployed from the first section 3 merge until task 4.11. Every user-facing task updates docs/user-guide.md and all 8 locale files under frontend/messages in the same PR. Until 4.15 drops it, every task that creates outfits keeps writing outfits.occasion from the suggestion or request that created the outfit.

- [x] 3.1 Record the learning baseline: distinct outfits rated, and the share of suggestion slates worn as suggested (ops, no PR) (WAR-50 done in Linear, no PR)
  Measured over at least 14 days of production data, which may include dates before 2.3. Done: both numbers and the window's dates recorded on the ticket before 4.11 starts.
- [x] 3.2 Add the new tables and columns in one additive Alembic revision (no data moved) (PR #157, merge c1b881c; revision ac1070000001)
  Contents (design Decision 1): outfit_wears, outfit_suggestions, outfit_photos, outfit_id_map, outfit_migration_runs (rerun marker and conflict report), inspiration_imports, notifications.suggestion_id (nullable), item_history.outfit_wear_id, the new outfit columns including a nullable identity_key, and per-type identity settings. Section 3 adds revisions `ac1070000001` (3.2), `ac1070000002` (3.33) and `ac1075000001` (3.54). Any further section 3 revision must also update the pre-migration upgrade target in 4.11 and the revision that 4.7 follows. Done includes recording the revision ID on the ticket for the cutover.
- [x] 3.3 Identity resolution for a set of pieces, and the per-type "counts toward the outfit" setting in Settings with role defaults and the new clothing types (PR #159, merge a977357)
  Every outfit written from here on gets an identity key; an outfit with no pieces is keyed by its own ID.
- [x] 3.4 Suggestion records: resolve each proposal to an outfit and write a dated suggestion with origin, proposed pieces, the status set, the viewed transition and the day view and Home Assistant open rules (PR #165, merge 9cc8468)
  Owns the viewed transition: the day view and suggest page reads mark a suggestion viewed; Home Assistant's today read marks the suggestion it returns once 3.8 moves it onto suggestions. The day view rule is the selected date (today or tomorrow); Home Assistant's is origin scheduled, local today, suggested or viewed.
- [x] 3.5 Rating bands and the never-suggest filter in suggestion generation, and the nightly expiry job (#203, 83021ab)
  Covers recommendation_service.py's eligibility. Expiry: reads treat an unanswered past suggestion as expired; a nightly worker job writes the status. It starts after 3.9 and 3.11, the first writers of never_at and outfits.rating; before them both columns are always empty and the filter would read nothing.
- [x] 3.6 Log and replace wears on the new tables: exact items, the per-user day guard with its server-side retry key, and skipping the day's other suggestions (PR #176, merge badfbbf)
  Covers wear_service.py. A different outfit on a logged day: 409 DAY_LOGGED in the app; Home Assistant's answer is 3.8's. Owns clearing never_at when a wear is logged.
- [x] 3.7 Undo a wear on the new tables: keep the rating and photos, restore suggestions, and still confirm washes
  Covers undo_wear_service.py: WASH_SINCE_WEAR confirmation stays; undo returns the linked suggestion and the day's skipped suggestions to suggested and keeps photos on the outfit.
- [x] 3.8 Move Home Assistant's wore-today, today and item thumbnail routes onto wears and suggestions with their responses unchanged
  Covers backend/app/api/ha.py: POST wore-today keeps 200 with already_logged true on a logged day; GET today and the item thumbnail route show the outfit worn today, else the newest suggestion live for Home Assistant. Its today read marks viewed only the suggestion it returns, and none when it returns a worn outfit (moved here from 3.4).
- [x] 3.9 "Not today" and "Never" dismiss actions, and swapping a piece on a suggestion before wearing it
- [x] 3.10 Outfit API read model with pieces, wears, photos, notes, rating, suggested dates and similar outfits
- [x] 3.11 Rate, change or clear an outfit's rating with or without a wear, and clear never-suggest on 4 or 5 stars
- [x] 3.12 Freeze counting pieces after a wear or rating with save as new; save replaces accept (#201, 0a07e69)
  Owns saved_at at runtime: save on a suggestion, studio and hand-made outfits.
- [x] 3.13 Outfit photos attach to wears or the outfit; the users.py selfie route and preview_compare_service read outfit photos (#195, 1ea38b2)
  Covers the selfie photo route in users.py and preview_compare_service.py, which read Outfit.selfie_paths today.
- [x] 3.14 Item deletion: archive-only for items in any wear or any worn or rated outfit; hard delete re-keys or folds only unworn, unrated outfits (#257, 366efaa)
  Enforced in the item delete code path; the outfit_items.item_id and item_history.item_id cascades stay. Fold rule and never-merge rule: design Decisions 4 and 10. Folds use the shared re-point-then-SQL-delete routine from 4.4 and 4.6 and record old IDs in outfit_id_map.
- [x] 3.15 Learning reads ratings once per outfit and each wear with the existing weights (#225, 4b2e14e)
- [x] 3.16 Learning reads Not today dismissals as weak signals (skipped, swapped and expired carry none) and never-suggest as a rejection, including the hourly learning job in workers/notifications.py (#233, 3560fab)
- [x] 3.17 Move pairings and studio onto the outfit API (#229, 650dba2)
  Follows 3.12, not the dismiss task: studio edits check accepted or rejected status (studio_service.py:312) to decide whether pieces may change, which becomes the freeze rule.
- [x] 3.18 Move inspiration and external outfits, including the external suggestion endpoint and inspiration delete, onto the outfit and suggestion APIs, with explicit image paths (#194, ee3c08c)
  Stores each inspiration image path explicitly instead of deriving it from the outfit ID. Each inspiration import keeps its own inspiration_imports row (keyed by its original ID, with payload and image path); the list and image routes in api/inspiration.py read it, so an import stays findable after its outfit merges.
- [x] 3.19 Move selfie confirm and considering previews (considering.py) onto the outfit and wear APIs (#244, d03807c)
  Selfie confirm and considering previews call studio create_from_scratch, so this follows 3.17.
- [x] 3.20 Move notifications and the family feed onto the outfit and suggestion APIs, with notification retry and undo by suggestion and wear IDs (#197, 1249b53)
  Retry and undo use notifications.suggestion_id.
- [x] 3.21 Analytics and the AI call query service read ratings, wears and suggestion statuses from the new tables (#209, f6956fc)
- [x] 3.22 An item's wear history and its list of outfits (items.py and the 1.7 route) read wears and outfits
- [x] 3.23 Trips plan days as suggestions on outfits, and deleting a trip never deletes a worn, rated or saved outfit (#202, 72b34e5)
  Covers trip_service.py, including TripService.delete, which today deletes every unworn outfit on the trip.
- [x] 3.24 Outfit page shows pieces, wears, photos, notes, rating, suggested dates and similar outfits, with Rate on the page (#235, 33a8963)
- [x] 3.25 Rate control on every outfit card (#205, 029b6a4)
- [x] 3.26 Outfits list defaults to worn, rated or saved outfits, with a "To rate" filter (#196, 949f2e0)
- [x] 3.27 Day view shows the selected date's open suggestions and uses "Not today", "Never", "I wore this" and swap on the new APIs (#193, 73965aa)
- [x] 3.28 History reads wears, undoes them and rates outfits on the new APIs (#200, c86d512)
- [x] 3.29 Suggest page uses "Not today", "Never", save and "I wore this" on the new APIs (#227, 6c1d5e4)
- [x] 3.30 Outfit delete rules on both delete endpoints (#228, 6f5200b)
  Covers DELETE /outfits/{id} (outfits.py:976) and POST /outfits/bulk/delete (outfits.py:783-872): refused for an outfit with a wear; otherwise removes its suggestions and photos and deletes their files in code, never through the ORM selfie hook on a row still in use.
- [x] 3.31 Stop writing a legacy outfit row per suggestion once the last reader has moved (#252, e53d036)
  Ends the interim legacy write that 3.4 keeps during the freeze (option B). With the 4.7 revision applied, generating the same pieces twice succeeds and writes two suggestions on one outfit.
- [x] 3.32 Stop writing legacy worn copies and user_feedback.worn_at once the last reader has moved, before the rehearsal (#255, 7d3e0f8)
  Ends WAR-47's interim dual write: log_worn writes only the outfit_wears row and its item rows, the day guard reads outfit_wears alone, and item_history.outfit_id points at the keyed outfit. Must land before 4.10, because 4.7 makes identity_key required and unique and an unkeyed worn copy would then fail on insert.
- [x] 3.33 Undo reopens the original suggestion of a swap that landed on another suggestion's pieces (#217, a53f2e9)
  Found by the 3.7 review: when a counting swap ends on another open suggestion's exact pieces, the wear links only that suggestion, so undo cannot reach the swapped original. Record the swap source so undo can reopen it under 3.7's linked-original rule.
- [x] 3.34 The family feed lists dated wears, and family ratings attach to the outfit (newest per person) (#198, 9d386b6)
  Split from 3.20 before review (size): 3.20 keeps notifications; this task carries the backend family feed and outfit-level family ratings.
- [x] 3.35 The family page reads the wear feed and rates outfits through the new family routes (#204, affaecf)
  The frontend family page and rating form move off GET /outfits?family_member_id= and /outfits/{id}/family-rating onto the 3.34 routes, before the old outfit code paths are removed.
- [x] 3.36 Deleting a trip clears its date from the calendar when another date reuses the day's outfit (#218, 2d614a9)
  Found after 3.23: a trip day that adopted its own dated row keeps scheduled_for on the deleted trip's date when another record still uses the outfit.
- [x] 3.37 Remove your own family rating through DELETE /families/outfits/{outfit_id}/rating, with the remove button restored (#210, eadaab0)
  Follow-up to 3.35, which dropped the button because 3.34 had no DELETE route. Lands before the cutover redeploy.
- [x] 3.38 The day view refreshes its suggestions after outfit, item, photo, wear and wash changes made elsewhere (#212, 51999a2)
  Found by the 3.27 review: seven hooks invalidate the outfit keys but not the day-suggestions key.
- [x] 3.39 After editing a worn or rated outfit, the editor opens the outfit the save landed on (#213, 94f5264)
  Found by the 3.12 review: PATCH can return another outfit ID, and the editor routes to the one it started from.
- [x] 3.40 The suggestion prompt lists the user's never-suggest outfits as outfits to avoid (#214, 8ed2597)
  Found by the 3.5 review: the filter after generation stays the guarantee; the prompt saves wasted calls.
- [x] 3.41 A family feed card shows the occasion the wear was logged for, not an open suggestion's occasion (#215, 8c65b2e)
  Found by the 3.34 review (low priority).
- [x] 3.42 Undo from the original suggestion's notification works after a swap onto another suggestion's pieces (#222, b75ddee)
  Found by the 3.33 lane: the notification lookup reads only suggestion_id; it also reads the swap source column.
- [x] 3.43 A wear that swapped onto another suggestion's pieces is flagged as a replacement (#223, aa5c943)
  Found by the 3.33 lane: replacement_record reads only suggestion_id (low priority).
- [x] 3.44 Rating a pairing that now matches a keyed outfit clears the old rating left on the pairing (#221, d0a7789)
  Found by the 3.21 review: set_rating leaves the earlier holder's rating (low priority; may be covered by 3.17).
- [x] 3.45 Each wear records the occasion it was logged for, and the family feed reads it (#226, 9933734)
  Follow-up to 3.41: replaces the lineage walk before 3.32 removes legacy worn copies.
- [x] 3.46 The Pairings pages read pairing suggestions, and pairings stop writing their own outfit row; the pages stay hidden until their redesign (WAR-257) (#243, c02dc14)
- [x] 3.47 The AI prompt's recent notes include notes on wears and outfits, each once (#245, 0f497e4)
  Reads outfit_wears.note, suggestion dismiss comments and outfits.notes instead of user_feedback.comment, leaving out text an outside agent authored.
- [x] 3.48 Undo and feedback act on one wear, not on an old outfit copy (WAR-244) (#246, b6c1f19)
- [x] 3.49 GET /wears lists each wear, and outfit replies say when an outfit was worn from its wears (WAR-245) (#248, 1bf8b3d)
- [x] 3.50 Suggestions, Home Assistant, replacements and Used in read what was worn from wear records (WAR-246) (#250, 53b5826)
- [x] 3.51 Your day, the calendar and the outfit page show what was worn from wear records (WAR-247) (#254, d79be96)
- [x] 3.52 One service merges outfits that end up with the same main pieces (#253, dcfe6fb)
  Item deletion (3.14) calls it and regrouping (4.8) will; it reuses the migration's combining rules and the re-point-then-delete routine.
- [x] 3.53 The wardrobe offers Archive when an item can't be deleted, lists archived items with Restore, and shows bulk results (WAR-249) (#259, 50052aa)
- [x] 3.54 Keeping updated_at during a re-point takes no table lock (WAR-253) (#258, ac3d217)
  A transaction-local setting that the trigger function honors replaces DISABLE TRIGGER, so item deletion can re-point in a normal request.
- [x] 3.55 Combining outfits keeps a Never mark set after the last wear (WAR-256) (#262, 6d1c80a)
  Design Decision 10, never-merge rule. It is one function, which the item delete fold uses and the regroup plan will.
- [x] 3.56 An outside agent cannot suggest an outfit marked Never (WAR-254) (#264, ec99c38)
  The external suggestion and pairing routes answer 409 OUTFIT_MARKED_NEVER and store nothing, and Never also withdraws the outfit's other open suggestions.

## 4. Migration and cutover

The migration is one script run in one transaction; tasks 4.1 to 4.6 are its steps, in order (design Decision 9). Task 4.11 is an ops task Mike runs. Tasks 4.14 to 4.16 merge after it.

- [x] 4.1 Migration step 1: group outfits by identity, pick survivors, write the ID map and explicit inspiration image paths, inside one transaction with the dry run (#234, 20c8d0c; #236, c7bf0dc)
  Design Decision 9, step 1. Item-less outfits are their own group. Also creates each legacy inspiration's inspiration_imports row under its original ID and re-points existing import rows to the survivor. Writes identity_key for every surviving and ungrouped outfit, so 4.7 can make it NOT NULL.
- [x] 4.2a Migration step 2a: classify every old row and move suggestions with their mapped status (#237, 2995488)
  Design Decision 9, step 2a and its bucket, suggestion and status rules.
- [x] 4.2b Migration step 2a, second half: move wears (with same-day collapse), their item history and photos, using the 4.2a classifier and link resolver (#238, 6fac263)
  Design Decision 9, step 2a and its field, wear, link, history, photo and merged payload rules.
  In step 4.2b, before step 3 and before task 4.4 repoints item_history.outfit_id, fill each migrated wear's null item_history.occasion from its own worn copy's outfits.occasion. Each history row keeps its own value, and readers of a collapsed wear take the newest non-null one, ordered `created_at DESC, id DESC`.
- [x] 4.3 Migration step 2b: move rating, display fields, notes, never, saved and family ratings (#239, ff7cd3f)
  Design Decision 9, step 2b and its field rules. Sets rated_at from the winning feedback row's created_at and never sets never_at.
- [x] 4.4 Migration step 3: re-point notifications, selfie confirms, preview feedback, previews, item history, outfit performances and trip days, and redirect old outfit IDs (#240, 52a8e23)
  Re-point rules: design Decision 9, step 3. The shared routine is backend/app/services/outfit_repoint.py, which 4.6, item deletion and regrouping also use.
  Design Decision 9, step 3. outfit_performances keeps the newest row per survivor (outfit_id is its primary key); preview_feedback and outfit_previews keep the newest row per unique key. First backfills notifications.suggestion_id from each notification's old outfit ID, then re-points. For replaces_outfit_id and cloned_from_outfit_id, each on its own: first map every link to its target's survivor and set to null those that then land in their own group (also after a later fold); the survivor keeps its own link, else takes the one from its oldest merged outfit that still has one; if the links then form a loop, the link of the youngest outfit in the loop is set to null and reported. The re-point-then-SQL-delete routine built here and in 4.6 is shared with the item-deletion fold (3.14) and regroup (4.8).
- [x] 4.5a Migration step 4, first half: snapshot, check runner and the structure checks, with rollback on failure (#241, 3d36315)
  Design Decision 9, step 4. The reference check covers inspiration_imports.outfit_id. It skips user_feedback and outfit_items of merged outfits, which 4.6's delete consumes.
- [x] 4.5b Migration step 4, second half: the text, photo, file, value and reported-loss checks (#242, b8e9d95)
  Design Decision 9, step 4. The second phase after 4.6 then runs both halves.
- [x] 4.5c Finished-run marker, and the migration command's output and exit codes (#247, 96af70d)
  Design Decision 9, rerun. The outfit_migration_runs row is written only after step 4.6, both check phases and the deferred constraint check. It holds no text or path; the command prints no stored value when it fails.
- [x] 4.6 Migration step 5: delete merged outfit rows with SQL Core after the reference check, then re-run the invariants before commit (#249, 5fbd787)
  Design Decision 9, step 5. Never deletes an Outfit through the ORM (preview.py:122-125 would delete its selfie files). delete_merged_outfits in services/outfit_repoint.py is the delete item deletion and regrouping call after repoint_outfits. The finished-run marker is written after this step and the constraint check.
- [x] 4.7 Alembic revision that makes the identity key NOT NULL and adds the unique (user, identity key) index, applied at cutover (#251, 77a9c91)
  Revision `ac1070000003`, chained after `ac1075000001`. Fails on any NULL or duplicate key, so it runs only after 4.6's commit.
- [x] 4.8 Changing which types count regroups the user's outfits from their wear records and reports merges and splits (#260, 2b4c6ca; #261, c8e7de7; #263, 8e51b40)
  Design Decision 10: the split keeps the outfit's own data on the original; merges use current fields and the never-merge rule. Regroups use the shared re-point-then-SQL-delete routine from 4.4 and 4.6. The settings screens and the 8 locale files under frontend/messages landed in #263 (WAR-250).
- [x] 4.8a Buying a considered piece combines the outfits that become the same (WAR-258) (#267, 2e2e3f3)
  Uses the regroup plan and apply, limited to the bought piece.
- [x] 4.8c Changing an item's type across the counting line regroups its outfits, from the item edit and the tagger (WAR-251) (#269, 41ed7fb)
  Both writers go through services/item_type_regroup.py.
- [x] 4.8b When a type change splits an outfit, both sides keep the rating, notes, family ratings and Never mark (WAR-260) (#268, 5dbe891)
  Design Decision 10. A mode of the shared regroup; the writers that change a type (WAR-251) call it.
- [ ] 4.9 Move the agent-config `wardrowbe` skill's suggest helper to the new suggestion API (agent-config repository; approve, do not merge)
  The lane stops at an approved PR and does not merge it, whatever its size; 4.11 merges it because the old API stays live until then.
- [ ] 4.10 Rehearse the cutover on a restored CT107 dump (ops, no PR)
  Same steps as 4.11 on a scratch database restored from the latest nightly dump, with the matching media (selfies, photos, inspiration images) restored beside it. A failure becomes a fix in 4.1 to 4.7 and the rehearsal repeats. Done: one clean run on a dump no older than 2 days, with the conflict report reviewed by Mike.
- [ ] 4.11 Cutover on CT107 (ops, no PR)
  Mike runs it. Requires 4.9 approved and unmerged. Order: build the new image without starting it; stop the app, worker, image worker and Home Assistant calls; take a fresh pg_dump; from the new image, `alembic upgrade ac1075000001` and run the migration; review its report; confirm that `outfit_migration_runs` has its row (an exit code alone does not prove the run finished); alembic upgrade head (4.7); start the new image; run `python -m app.cli.recompute_learning` once (it rebuilds every active user; resume only after it exits 0), because stored pair and profile rows keep legacy counts until rebuilt; merge 4.9; resume. Recovery before resume: restore the dump and restart the last deployed commit. After resume: fix forward with the ID map; restore the dump only after exporting wears, ratings and suggestions written since resume. Done: CT107 on the new code with writes resumed, checks passing and 4.9 merged.
- [ ] 4.12 Soak: 7 days on the new model before legacy removal (ops, no PR)
  Done: 7 days after resume with no restore and no open migration defect, confirmed by Mike on the ticket.
- [ ] 4.13 Compare learning against the baseline one month after cutover (ops, no PR)
  Done: the 3.1 numbers measured again over the month after cutover and both sets recorded on the ticket.
- [ ] 4.14 Remove the old outfit code paths: lookbook cloning, worn copies, per-outfit feedback rows and old status handling
  Starts only after the 4.12 soak. Code only; the schema drop is 4.15.
- [ ] 4.15 Drop the legacy schema: user_feedback and the old outfit columns, in one Alembic revision
- [ ] 4.16 After logging a wear, ask Fresh or Needs wash for each piece on a hand-marked clothing type
  Updates docs/user-guide.md and all 8 locale files under frontend/messages in the same PR.

## Keel

```json keel
{
  "version": 1,
  "tasks": [
    {"task": "1.1", "ticket": "WAR-54", "noPr": null, "dependsOn": [], "complexity": "standard", "gate": "mutation"},
    {"task": "1.2", "ticket": "WAR-51", "noPr": null, "dependsOn": ["1.1"], "complexity": "standard", "gate": "mutation"},
    {"task": "1.3", "ticket": "WAR-59", "noPr": null, "dependsOn": ["1.2"], "complexity": "standard", "gate": "mutation"},
    {"task": "1.4", "ticket": "WAR-58", "noPr": null, "dependsOn": [], "complexity": "standard", "gate": "mutation"},
    {"task": "1.5", "ticket": "WAR-52", "noPr": null, "dependsOn": ["1.4"], "complexity": "standard", "gate": "mutation"},
    {"task": "1.6", "ticket": "WAR-57", "noPr": null, "dependsOn": [], "complexity": "standard", "gate": "mutation"},
    {"task": "1.7", "ticket": "WAR-56", "noPr": null, "dependsOn": [], "complexity": "standard", "gate": "mutation"},
    {"task": "1.8", "ticket": "WAR-55", "noPr": null, "dependsOn": [], "complexity": "standard", "gate": "mutation"},
    {"task": "1.9", "ticket": "WAR-53", "noPr": "SPIKE", "dependsOn": [], "complexity": "judgment", "gate": "none"},
    {"task": "1.10", "ticket": "WAR-32", "noPr": null, "dependsOn": ["1.9", "1.5", "1.8"], "complexity": "standard", "gate": "mutation"},
    {"task": "2.1", "ticket": "WAR-60", "noPr": null, "dependsOn": [], "complexity": "standard", "gate": "mutation"},
    {"task": "2.2", "ticket": "WAR-62", "noPr": null, "dependsOn": [], "complexity": "standard", "gate": "mutation"},
    {"task": "2.3", "ticket": "WAR-31", "noPr": "OPS", "dependsOn": ["1.3", "1.6", "1.7", "1.10", "2.1", "2.2"], "complexity": "standard", "gate": "none"},
    {"task": "3.1", "ticket": "WAR-50", "noPr": "OPS", "dependsOn": [], "complexity": "standard", "gate": "none"},
    {"task": "3.2", "ticket": "WAR-49", "noPr": null, "dependsOn": ["2.3"], "complexity": "judgment", "gate": "mutation"},
    {"task": "3.3", "ticket": "WAR-48", "noPr": null, "dependsOn": ["3.2"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.4", "ticket": "WAR-46", "noPr": null, "dependsOn": ["3.3"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.5", "ticket": "WAR-30", "noPr": null, "dependsOn": ["3.4", "3.9", "3.11"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.6", "ticket": "WAR-47", "noPr": null, "dependsOn": ["3.4"], "complexity": "judgment", "gate": "mutation"},
    {"task": "3.7", "ticket": "WAR-29", "noPr": null, "dependsOn": ["3.6"], "complexity": "judgment", "gate": "mutation"},
    {"task": "3.8", "ticket": "WAR-28", "noPr": null, "dependsOn": ["3.6"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.9", "ticket": "WAR-43", "noPr": null, "dependsOn": ["3.6"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.10", "ticket": "WAR-45", "noPr": null, "dependsOn": ["3.6"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.11", "ticket": "WAR-27", "noPr": null, "dependsOn": ["3.10"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.12", "ticket": "WAR-26", "noPr": null, "dependsOn": ["3.10"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.13", "ticket": "WAR-25", "noPr": null, "dependsOn": ["3.10"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.14", "ticket": "WAR-24", "noPr": null, "dependsOn": ["3.52", "3.13", "3.54", "4.4", "4.6", "3.55"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.15", "ticket": "WAR-42", "noPr": null, "dependsOn": ["3.11"], "complexity": "judgment", "gate": "mutation"},
    {"task": "3.16", "ticket": "WAR-23", "noPr": null, "dependsOn": ["3.9", "3.15"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.17", "ticket": "WAR-41", "noPr": null, "dependsOn": ["3.12"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.18", "ticket": "WAR-22", "noPr": null, "dependsOn": ["3.10"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.19", "ticket": "WAR-40", "noPr": null, "dependsOn": ["3.13", "3.17"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.20", "ticket": "WAR-21", "noPr": null, "dependsOn": ["3.7", "3.10"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.21", "ticket": "WAR-20", "noPr": null, "dependsOn": ["3.10"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.22", "ticket": "WAR-19", "noPr": null, "dependsOn": ["3.10"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.23", "ticket": "WAR-18", "noPr": null, "dependsOn": ["3.10"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.24", "ticket": "WAR-39", "noPr": null, "dependsOn": ["3.11", "3.13"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.25", "ticket": "WAR-17", "noPr": null, "dependsOn": ["3.11"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.26", "ticket": "WAR-38", "noPr": null, "dependsOn": ["3.10"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.27", "ticket": "WAR-36", "noPr": null, "dependsOn": ["3.9", "3.10"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.28", "ticket": "WAR-16", "noPr": null, "dependsOn": ["3.7", "3.11"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.29", "ticket": "WAR-15", "noPr": null, "dependsOn": ["3.10", "3.12", "3.9"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.30", "ticket": "WAR-14", "noPr": null, "dependsOn": ["3.12", "3.13"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.31", "ticket": "WAR-217", "noPr": null, "dependsOn": ["3.4", "3.8", "3.19", "3.20", "3.23", "3.27", "3.29"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.32", "ticket": "WAR-220", "noPr": null, "dependsOn": ["3.6", "3.7", "3.8", "3.15", "3.21", "3.22", "3.26", "3.28", "3.45"], "complexity": "judgment", "gate": "mutation"},
    {"task": "3.33", "ticket": "WAR-221", "noPr": null, "dependsOn": ["3.7", "3.9"], "complexity": "judgment", "gate": "mutation"},
    {"task": "3.34", "ticket": "WAR-222", "noPr": null, "dependsOn": ["3.6", "3.10"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.35", "ticket": "WAR-223", "noPr": null, "dependsOn": ["3.34"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.36", "ticket": "WAR-225", "noPr": null, "dependsOn": ["3.23"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.37", "ticket": "WAR-227", "noPr": null, "dependsOn": ["3.35"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.38", "ticket": "WAR-228", "noPr": null, "dependsOn": ["3.27"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.39", "ticket": "WAR-229", "noPr": null, "dependsOn": ["3.12"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.40", "ticket": "WAR-230", "noPr": null, "dependsOn": ["3.5"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.41", "ticket": "WAR-231", "noPr": null, "dependsOn": ["3.34"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.42", "ticket": "WAR-232", "noPr": null, "dependsOn": ["3.33"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.43", "ticket": "WAR-233", "noPr": null, "dependsOn": ["3.33"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.44", "ticket": "WAR-234", "noPr": null, "dependsOn": ["3.11"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.45", "ticket": "WAR-235", "noPr": null, "dependsOn": ["3.41"], "complexity": "judgment", "gate": "mutation"},
    {"task": "3.46", "ticket": "WAR-237", "noPr": null, "dependsOn": ["3.17"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.47", "ticket": "WAR-241", "noPr": null, "dependsOn": ["3.17", "3.24"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.48", "ticket": "WAR-244", "noPr": null, "dependsOn": ["3.45"], "complexity": "judgment", "gate": "mutation"},
    {"task": "3.49", "ticket": "WAR-245", "noPr": null, "dependsOn": ["3.48"], "complexity": "judgment", "gate": "mutation"},
    {"task": "3.50", "ticket": "WAR-246", "noPr": null, "dependsOn": ["3.48"], "complexity": "judgment", "gate": "mutation"},
    {"task": "3.51", "ticket": "WAR-247", "noPr": null, "dependsOn": ["3.48", "3.49"], "complexity": "judgment", "gate": "mutation"},
    {"task": "3.52", "ticket": "WAR-248", "noPr": null, "dependsOn": ["4.3", "4.4", "4.6"], "complexity": "judgment", "gate": "mutation"},
    {"task": "3.53", "ticket": "WAR-249", "noPr": null, "dependsOn": ["3.14"], "complexity": "standard", "gate": "mutation"},
    {"task": "3.54", "ticket": "WAR-253", "noPr": null, "dependsOn": [], "complexity": "judgment", "gate": "mutation"},
    {"task": "3.55", "ticket": "WAR-256", "noPr": null, "dependsOn": ["3.52"], "complexity": "judgment", "gate": "mutation"},
    {"task": "3.56", "ticket": "WAR-254", "noPr": null, "dependsOn": ["3.9"], "complexity": "standard", "gate": "mutation"},
    {"task": "4.1", "ticket": "WAR-37", "noPr": null, "dependsOn": ["3.13", "3.18"], "complexity": "judgment", "gate": "mutation"},
    {"task": "4.2a", "ticket": "WAR-13", "noPr": null, "dependsOn": ["4.1"], "complexity": "judgment", "gate": "mutation"},
    {"task": "4.2b", "ticket": "WAR-240", "noPr": null, "dependsOn": ["4.2a"], "complexity": "judgment", "gate": "mutation"},
    {"task": "4.3", "ticket": "WAR-12", "noPr": null, "dependsOn": ["4.2b"], "complexity": "judgment", "gate": "mutation"},
    {"task": "4.4", "ticket": "WAR-11", "noPr": null, "dependsOn": ["4.3", "3.23"], "complexity": "standard", "gate": "mutation"},
    {"task": "4.5a", "ticket": "WAR-10", "noPr": null, "dependsOn": ["4.4"], "complexity": "judgment", "gate": "mutation"},
    {"task": "4.5b", "ticket": "WAR-243", "noPr": null, "dependsOn": ["4.5a"], "complexity": "judgment", "gate": "mutation"},
    {"task": "4.5c", "ticket": "WAR-242", "noPr": null, "dependsOn": ["4.5b"], "complexity": "standard", "gate": "mutation"},
    {"task": "4.6", "ticket": "WAR-9", "noPr": null, "dependsOn": ["4.5b"], "complexity": "standard", "gate": "mutation"},
    {"task": "4.7", "ticket": "WAR-8", "noPr": null, "dependsOn": ["4.6"], "complexity": "mechanical", "gate": "mutation"},
    {"task": "4.8", "ticket": "WAR-44", "noPr": null, "dependsOn": ["3.52", "3.12", "3.13", "4.2a", "4.2b", "4.4", "4.6", "3.55"], "complexity": "judgment", "gate": "mutation"},
    {"task": "4.8a", "ticket": "WAR-258", "noPr": null, "dependsOn": ["4.8"], "complexity": "judgment", "gate": "mutation"},
    {"task": "4.8b", "ticket": "WAR-260", "noPr": null, "dependsOn": ["4.8a"], "complexity": "judgment", "gate": "mutation"},
    {"task": "4.8c", "ticket": "WAR-251", "noPr": null, "dependsOn": ["4.8b"], "complexity": "judgment", "gate": "mutation"},
    {"task": "4.9", "ticket": "WAR-35", "noPr": null, "dependsOn": ["3.18"], "complexity": "standard", "gate": "mutation"},
    {"task": "4.10", "ticket": "WAR-7", "noPr": "OPS", "dependsOn": ["3.32", "3.33", "3.34", "3.35", "3.2", "3.3", "3.4", "3.5", "3.6", "3.7", "3.8", "3.9", "3.10", "3.11", "3.12", "3.13", "3.14", "3.15", "3.16", "3.17", "3.18", "3.19", "3.20", "3.21", "3.22", "3.23", "3.24", "3.25", "3.26", "3.27", "3.28", "3.29", "3.30", "3.31", "3.47", "3.48", "3.49", "3.50", "3.52", "3.53", "4.1", "4.2a", "4.2b", "4.3", "4.4", "4.5a", "4.5b", "4.5c", "4.6", "4.7", "4.8", "4.8a", "4.8c", "3.54", "3.46", "3.51", "3.55"], "complexity": "judgment", "gate": "none"},
    {"task": "4.11", "ticket": "WAR-34", "noPr": "OPS", "dependsOn": ["3.1", "4.10"], "complexity": "judgment", "gate": "none"},
    {"task": "4.12", "ticket": "WAR-6", "noPr": "OPS", "dependsOn": ["4.11"], "complexity": "standard", "gate": "none"},
    {"task": "4.13", "ticket": "WAR-5", "noPr": "OPS", "dependsOn": ["4.11"], "complexity": "standard", "gate": "none"},
    {"task": "4.14", "ticket": "WAR-33", "noPr": null, "dependsOn": ["4.12"], "complexity": "judgment", "gate": "mutation"},
    {"task": "4.15", "ticket": "WAR-4", "noPr": null, "dependsOn": ["4.14"], "complexity": "judgment", "gate": "mutation"},
    {"task": "4.16", "ticket": "WAR-61", "noPr": null, "dependsOn": ["4.11"], "complexity": "standard", "gate": "mutation"}
  ]
}
```
