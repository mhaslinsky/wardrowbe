# Tasks

## 1. Upstream sync before the hard fork

Each port cherry-picks the upstream merge commit onto `deploy/home`, resolves conflicts toward the fork, keeps the 8 locale files in step and updates the user guide.

- [ ] 1.1 Port upstream #367: background removal runs once on the image worker
- [ ] 1.2 Port upstream #381 and the Dec 8 to 10 photo-job and archived-item fixes
- [ ] 1.3 Port upstream #302: split a photo of several garments into separate items
- [ ] 1.4 Port upstream #300: edit an item's AI tags and its second and third colours
- [ ] 1.5 Port upstream #301: re-analyse an item and replace the AI's earlier tags
- [ ] 1.6 Port upstream #394: show the whole item photo instead of cropping tall garments
- [ ] 1.7 Port upstream #384: list the outfits and pairings that use an item
- [ ] 1.8 Port upstream #346: export the wardrobe as an AI assistant skill or a catalogue
- [x] 1.9 Rule keep, adapt or skip on the overlapping upstream changes: new clothing types, "don't suggest in outfits", layering (spike, no PR)
  Ruled Dec 16 by Mike: take the new clothing types (task 1.10), skip "don't suggest in outfits" and the layering changes.
- [ ] 1.10 Port upstream's new clothing types: leggings, camisole, bodysuit, sweatshirt, heels, flats, overalls, poncho, watch

## 2. Ship on today's model

- [ ] 2.1 Rate a worn outfit from its own page and card, not only from History
- [ ] 2.2 Laundry mode per clothing type: count wears, or mark dirty by hand

## 3. One outfit record (the hard fork)

Rewrite PRs merge to `deploy/home`; CT107 is not redeployed until task 3.17.

- [ ] 3.1 Record the learning baseline before the rewrite: distinct outfits rated, and the share of suggestion slates worn as suggested (ops, no PR)
- [ ] 3.2 Add the new tables and columns: wears, suggestions, photos, the wear link on item history, outfit rating, never-suggest and identity key, and per-type identity settings (additive migration, no data moved)
- [ ] 3.3 Per-type "counts toward the outfit" setting in Settings, with the default list, and identity resolution for a set of pieces
- [ ] 3.4 Log, replace and undo wears on the new tables with exact items and a retry key, and move Home Assistant "Wore it" onto them with its response unchanged
- [ ] 3.5 Suggestion generation resolves each proposal to an outfit, writes a dated suggestion record, and applies the rating bands and never-suggest filter
- [ ] 3.6 "Not today" and "Never" dismiss actions, and swapping a piece on a suggestion before wearing it
- [ ] 3.7 Outfit API: one read model with wears, photos, notes, rating and suggested dates; rate with or without a wear; freeze counting pieces after a wear or rating; photos attach to wears
- [ ] 3.8 Learning reads ratings once per outfit, wears as a weaker positive, and suggestion dismissals as weak signals with their context
- [ ] 3.9 Move pairings, studio, inspiration and external outfits onto the outfit API
- [ ] 3.10 Move selfie confirm, notifications, the family feed and considering previews onto the outfit and wear APIs
- [ ] 3.11 Outfit page shows pieces, wears, photos, notes, rating and similar outfits, with Rate on the page and on every outfit card
- [ ] 3.12 Outfits list defaults to worn, rated or saved outfits, with a "To rate" filter
- [ ] 3.13 Day view, History and the suggest page use "Not today", "Never", "I wore this" and swap on the new APIs
- [ ] 3.14 Changing which types count regroups the user's outfits from their wear records and reports merges and splits
- [ ] 3.15 Migration script: dry run, merge rules, conflict report, laundry invariant checks with rollback, and the old-to-new outfit ID map with redirects
- [ ] 3.16 Move the agent-config `wardrowbe` skill's suggest helper to the new suggestion API (agent-config repository)
- [ ] 3.17 Cutover on CT107: rehearse on a restored dump, then pause writes, dump, migrate, check, deploy and resume (ops, no PR)
- [ ] 3.18 Remove the old copy paths (lookbook cloning, worn copies, per-outfit feedback rows) and add the per-user unique identity constraint
- [ ] 3.19 After logging a wear, ask Fresh or Needs wash for each piece on a hand-marked clothing type

## Keel

```json keel
{
  "version": 1,
  "tasks": [
    { "task": "1.1", "ticket": "PER-1065", "noPr": null, "dependsOn": [], "complexity": "standard", "gate": "mutation" },
    { "task": "1.2", "ticket": "PER-1068", "noPr": null, "dependsOn": ["1.1"], "complexity": "standard", "gate": "mutation" },
    { "task": "1.3", "ticket": "PER-1060", "noPr": null, "dependsOn": ["1.1"], "complexity": "standard", "gate": "mutation" },
    { "task": "1.4", "ticket": "PER-1061", "noPr": null, "dependsOn": [], "complexity": "standard", "gate": "mutation" },
    { "task": "1.5", "ticket": "PER-1067", "noPr": null, "dependsOn": ["1.4"], "complexity": "standard", "gate": "mutation" },
    { "task": "1.6", "ticket": "PER-1062", "noPr": null, "dependsOn": [], "complexity": "standard", "gate": "mutation" },
    { "task": "1.7", "ticket": "PER-1063", "noPr": null, "dependsOn": [], "complexity": "standard", "gate": "mutation" },
    { "task": "1.8", "ticket": "PER-1064", "noPr": null, "dependsOn": [], "complexity": "standard", "gate": "mutation" },
    { "task": "1.9", "ticket": "PER-1066", "noPr": "SPIKE", "dependsOn": [], "complexity": "judgment", "gate": "none" },
    { "task": "1.10", "ticket": "PER-1088", "noPr": null, "dependsOn": ["1.9"], "complexity": "standard", "gate": "mutation" },
    { "task": "2.1", "ticket": "PER-1058", "noPr": null, "dependsOn": [], "complexity": "standard", "gate": "mutation" },
    { "task": "2.2", "ticket": "PER-1056", "noPr": null, "dependsOn": [], "complexity": "standard", "gate": "mutation" },
    { "task": "3.1", "ticket": "PER-1069", "noPr": "OPS", "dependsOn": [], "complexity": "standard", "gate": "none" },
    { "task": "3.2", "ticket": "PER-1070", "noPr": null, "dependsOn": ["1.2", "1.3", "1.5", "1.6", "1.7", "1.8", "1.10", "2.1"], "complexity": "judgment", "gate": "mutation" },
    { "task": "3.3", "ticket": "PER-1071", "noPr": null, "dependsOn": ["3.2", "2.2"], "complexity": "standard", "gate": "mutation" },
    { "task": "3.4", "ticket": "PER-1072", "noPr": null, "dependsOn": ["3.2"], "complexity": "judgment", "gate": "mutation" },
    { "task": "3.5", "ticket": "PER-1073", "noPr": null, "dependsOn": ["3.3"], "complexity": "standard", "gate": "mutation" },
    { "task": "3.6", "ticket": "PER-1076", "noPr": null, "dependsOn": ["3.4", "3.5"], "complexity": "standard", "gate": "mutation" },
    { "task": "3.7", "ticket": "PER-1074", "noPr": null, "dependsOn": ["3.3", "3.4"], "complexity": "standard", "gate": "mutation" },
    { "task": "3.8", "ticket": "PER-1077", "noPr": null, "dependsOn": ["3.5", "3.7"], "complexity": "judgment", "gate": "mutation" },
    { "task": "3.9", "ticket": "PER-1078", "noPr": null, "dependsOn": ["3.7"], "complexity": "standard", "gate": "mutation" },
    { "task": "3.10", "ticket": "PER-1079", "noPr": null, "dependsOn": ["3.4", "3.7"], "complexity": "standard", "gate": "mutation" },
    { "task": "3.11", "ticket": "PER-1080", "noPr": null, "dependsOn": ["3.7"], "complexity": "standard", "gate": "mutation" },
    { "task": "3.12", "ticket": "PER-1081", "noPr": null, "dependsOn": ["3.7"], "complexity": "standard", "gate": "mutation" },
    { "task": "3.13", "ticket": "PER-1083", "noPr": null, "dependsOn": ["3.6"], "complexity": "standard", "gate": "mutation" },
    { "task": "3.14", "ticket": "PER-1075", "noPr": null, "dependsOn": ["3.3", "3.4"], "complexity": "judgment", "gate": "mutation" },
    { "task": "3.15", "ticket": "PER-1082", "noPr": null, "dependsOn": ["3.5", "3.7"], "complexity": "judgment", "gate": "mutation" },
    { "task": "3.16", "ticket": "PER-1084", "noPr": null, "dependsOn": ["3.6"], "complexity": "standard", "gate": "mutation" },
    { "task": "3.17", "ticket": "PER-1085", "noPr": "OPS", "dependsOn": ["3.1", "3.8", "3.9", "3.10", "3.11", "3.12", "3.13", "3.14", "3.15", "3.16"], "complexity": "judgment", "gate": "none" },
    { "task": "3.18", "ticket": "PER-1086", "noPr": null, "dependsOn": ["3.17"], "complexity": "judgment", "gate": "mutation" },
    { "task": "3.19", "ticket": "PER-1057", "noPr": null, "dependsOn": ["3.17"], "complexity": "standard", "gate": "mutation" }
  ]
}
```
