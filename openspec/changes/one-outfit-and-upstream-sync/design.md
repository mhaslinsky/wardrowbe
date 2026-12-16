# Design

## Context

Today one `outfits` table (`backend/app/models/outfit.py`) holds AI suggestions (`scheduled_for` set, `status` pending through expired), lookbook templates (`source` manual, no date) and worn copies (`cloned_from_outfit_id`). `user_feedback` is one row per outfit with a single `worn_at` and the star rating. `item_history` records each item wear and drives `wears_since_wash` and `needs_wash`. Per-date context (weather, `occasion` NOT NULL, reasoning, the AI response, sent and viewed times) sits on the outfit row. `user_feedback`, `family_outfit_ratings`, previews and `outfit_performances` cascade on outfit delete; `item_history.outfit_id` is SET NULL. The Home Assistant `wore-today` route picks `source == scheduled`, `scheduled_for == today` and a live status, and guards the day with `UserFeedback.worn_at == today` (`backend/app/api/ha.py`). The learner turns accepted, rejected and rated outfits into item-pair scores (`backend/app/services/learning_service.py`).

The fork is one user plus a few testers on CT107, with nightly backups. Deploys are manual (`/opt/wardrowbe-build.sh`, then a compose restart).

## Goals / Non-Goals

**Goals:**

- One outfit per identity, carrying its wears, photos, notes, rating and "never" flag.
- Per-date suggestion context and status kept separately from the outfit, so "not today" never bans an outfit.
- Exact items per wear, so laundry stays correct when ride-along pieces change.
- A migration that loses nothing and changes no laundry count.
- Upstream features worth keeping ported first, while they still apply cleanly.

**Non-Goals:**

- A broader UI overhaul (a later design panel).
- Stored outfit "families"; outfits one piece apart are computed for display only.
- An event log of rating changes; the current rating is kept, the old one is not.
- Staying mergeable with upstream outfit code after the cutover.

## Decisions

1. **Three records behind one outfit.** `outfits` keeps identity, notes, `rating`, `never_at` and display fields. New `outfit_wears` (outfit, local date, retry key, note, optional suggestion link) and `outfit_suggestions` (outfit, date, weather, occasion, reasoning, AI call, status, replaces link). `item_history` gains `outfit_wear_id`, so each wear lists exactly what was worn. Photos move to `outfit_photos` with an optional wear link. Alternative rejected: one table with a kind column, which is what produces today's copies.
2. **Identity key computed from counting pieces.** A per-user setting per clothing type says whether that type counts toward identity; a type with no setting counts. The key is the sorted set of counting item IDs; if it has no top-plus-bottom or full-body piece, the whole set is the key. A unique constraint on (user, key) is added only after the migration merges duplicates. The panel majority chose this over exact-set identity with display grouping, and Mike made the type list user-configurable.
3. **Counting pieces freeze once worn or rated.** Changing one creates or finds the other outfit ("save as new"). Name, notes, photos and ride-along defaults stay editable. Deleting an item does not silently re-key an outfit: the outfit keeps a tombstone of the missing piece and is excluded from suggestions.
4. **Rating and eligibility.** One nullable 1 to 5 rating per outfit, set with or without a wear. Eligible to suggest: not `never_at`, and rating null or 4 to 5. Rating 3: only when no eligible outfit fits the day. Rating 1 to 2 sets the outfit as never-suggest. Eligibility is checked after identity resolution, so an AI-generated set that resolves to a banned outfit is dropped even with new socks.
5. **Dismiss actions.** "Not today" sets the suggestion's status. "Never" sets `never_at` on the outfit; wearing it or rating it 4 to 5 clears it. A swap of a counting piece before wearing resolves to the other outfit and marks the suggestion `swapped`; a ride-along swap changes only that wear's items.
6. **Wears.** Logging a wear writes the wear row and its `item_history` rows in one transaction, with a retry key so a repeated Home Assistant tap or client retry writes once. One wear per outfit per local day, matching today's guard. Undo removes the wear and its item rows and restores laundry counts the way today's undo does.
7. **Learning.** Ratings come from the outfit and count once. Wears count as a weaker positive. "Not today" and skips come from suggestions as weak signals with their weather and occasion. Item-pair scores keep their current formula; only their inputs move.
8. **Migration.** A script groups each user's outfits by identity key, picks a survivor per group, and moves rows rather than deleting through cascades. Rules: newest non-null rating wins; notes concatenate with dates; photos move to their wears (or to the outfit when undated); family ratings keep the newest per person; previews keep the newest; AI call records and `replaces_outfit_id` move to suggestion rows; an old rejected row sets `never_at` only if that outfit was never later worn or accepted. Conflicts go into a report for Mike. The script has a dry-run mode and writes an old-to-new ID map.
9. **Cutover.** Rewrite PRs merge to `deploy/home` behind the new tables, but CT107 is not redeployed until the cutover. Urgent fixes in that window branch from the last deployed commit. Cutover: pause writes (stop the app and worker), fresh `pg_dump`, run the migration, check invariants (`item_history` row count, every item's `wear_count` and `needs_wash` unchanged, every old outfit ID mapped), deploy, resume. The same steps run first on a restored copy of the dump.
10. **Upstream ports land before the rewrite** and each is a cherry-pick of the upstream merge commit onto `deploy/home`, resolving conflicts in favor of the fork. Ports that touch the image worker (single background removal, photo-job fixes, multi-garment split) run in sequence to avoid conflicts.

## Risks / Trade-offs

- [A merged outfit shares one rating across belt or sock variants] → Mike can make any type count toward identity in Settings; wears keep exact items, so regrouping is possible.
- [Long deploy freeze while the rewrite lands] → keep the rewrite PRs small and land them back to back; a fix in the freeze window goes out from the last deployed commit.
- [Migration bug found days later costs a day of wears] → rehearsal on a restored copy, invariant checks before resuming writes, the pre-cutover dump and the ID map kept.
- [Learning signal changes on cutover day] → record a baseline (distinct outfits rated, share of suggestion slates worn as suggested) before the cutover and compare after a month.
- [Agent tooling writes suggestions through the old API] → the `wardrowbe` skill helper change ships with the cutover.
- [Upstream ports are large (up to about 2,300 lines, mostly reviewed upstream code and translations)] → each is its own PR and review panel; conflicts resolve toward the fork.
