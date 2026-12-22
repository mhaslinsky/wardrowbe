## Purpose

Moves every user's existing outfits, wears, photos, notes, ratings and AI records onto the one-outfit model once, without losing data or changing laundry counts.

## ADDED Requirements

### Requirement: Existing outfits merge by identity without losing records

The migration SHALL group each user's existing outfits by identity, keep the oldest outfit per group, and move every wear, photo, note, rating, family rating, preview and AI call record from the others onto it or onto the matching wear or suggestion. Outfits with no pieces SHALL stay separate. Before any merge, each inspiration image path SHALL be stored explicitly on its record.

#### Scenario: Lookbook template and its worn copy

- **GIVEN** a lookbook outfit holding a photo and its worn copy holding the Nov 24 wear
- **WHEN** the migration runs
- **THEN** one outfit remains with the Nov 24 wear and the photo
- **AND** the photo file is still on disk

#### Scenario: Two inspiration imports with no items

- **GIVEN** two inspiration outfits with no matched items
- **WHEN** the migration runs
- **THEN** both outfits remain, each with its own image

### Requirement: The migration moves data before it deletes anything

The migration SHALL run in this order: group and map, move fields, re-point every reference to merged outfits, check that no row still points at a merged outfit, then delete merged outfit rows with direct SQL statements, never through the ORM. No foreign key cascade or file cleanup SHALL fire on a row that still holds data.

#### Scenario: A notification on a merged copy

- **GIVEN** a notification linked to an outfit that merges into another
- **WHEN** the migration deletes the merged outfit row
- **THEN** the notification already points at the survivor

### Requirement: Every old record lands on the row it describes

Each dated suggestion SHALL become a suggestion record with its origin taken from the old source, and each worn copy a wear. Comfort and style ratings, modification notes and wore-instead items SHALL move to their wear; a comment or wore-instead list on an unworn row SHALL move to its suggestion. Undated inspiration and external outfits SHALL become outfits with no suggestion.

#### Scenario: An undated inspiration outfit

- **GIVEN** an inspiration outfit with no date and an image in its payload
- **WHEN** the migration runs
- **THEN** it is an outfit with its payload and image kept
- **AND** it has no suggestion record

### Requirement: Inspiration imports stay findable after a merge

Before any merge, the migration SHALL give each inspiration import its own record under its original ID, holding its payload and image path, so the inspiration list and image routes still find it after its outfit merges.

#### Scenario: An inspiration outfit merges into a worn outfit

- **GIVEN** an inspiration import whose pieces match an outfit the user already wore
- **WHEN** the migration merges them
- **THEN** the inspiration list still shows the import
- **AND** its image still loads by its original ID

### Requirement: Old statuses map onto the new suggestion statuses

The migration SHALL give each suggestion the first status that applies: worn when the row has its own wear; not today when it was rejected; a copy's status when a worn copy decides it; otherwise pending and sent become suggested, viewed and accepted become viewed, skipped stays skipped and expired stays expired. A row then suggested or viewed and dated before its user's local date at the run SHALL become expired. An accepted suggestion SHALL mark the outfit saved.

#### Scenario: An old accepted suggestion never worn

- **GIVEN** a suggestion for Nov 2 that was accepted and never worn
- **WHEN** the migration runs in December
- **THEN** its suggestion status is expired
- **AND** its outfit is saved

#### Scenario: An old rejection keeps its status

- **GIVEN** a suggestion for Nov 2 that was rejected
- **WHEN** the migration runs in December
- **THEN** its suggestion status is not today

### Requirement: A same-day worn copy decides its suggestion's status

When a worn copy replaces a suggestion that has no wear and was not rejected, and was worn on the suggestion's own date, the migration SHALL map the suggestion to worn if the copy has the same survivor and to swapped if it does not. A copy worn on another date SHALL change nothing.

#### Scenario: Another outfit worn that day

- **GIVEN** a suggestion for Nov 2 and a copy of different pieces that replaced it, worn Nov 2
- **WHEN** the migration runs
- **THEN** the suggestion status is swapped

### Requirement: Merge conflicts resolve by fixed rules and are reported

When merged outfits disagree, the migration SHALL keep the non-null rating whose feedback row was created last, breaking ties by the newest outfit; take each display field from the newest user-made row with a value, else the newest AI row, treating an automatic card image as unset; join notes with their dates; keep the newest preview and newest family rating per person; and set never-suggest only when a row was rejected and none was worn. It SHALL report every conflict.

#### Scenario: Two ratings in one group

- **GIVEN** two outfits in one group whose feedback rows were created on Oct 1 with rating 2 and on Nov 1 with rating 5
- **WHEN** the migration runs
- **THEN** the merged outfit is rated 5
- **AND** the conflict appears in the report

#### Scenario: A hand-set name beats the AI name

- **GIVEN** a group with an AI suggestion named "Casual Friday" and a newer lookbook copy named "Office blues"
- **WHEN** the migration runs
- **THEN** the merged outfit is named "Office blues"

#### Scenario: A rejected outfit later worn

- **GIVEN** a group with one rejected suggestion and one worn copy
- **WHEN** the migration runs
- **THEN** the merged outfit is not marked never-suggest

### Requirement: Same-day wears in a group collapse to one

When two outfits in one group were worn on the same local day, the migration SHALL make one wear for that day, link every item record of both to it without deleting any, join their notes and modification notes, combine their wore-instead lists, keep the newest comfort and style values, and report the collapse. Wears of different outfits on one day SHALL be kept and reported.

#### Scenario: Template and copy both marked worn on Nov 24

- **GIVEN** two outfits in one group, each with a Nov 24 wear
- **WHEN** the migration runs
- **THEN** the merged outfit has one Nov 24 wear holding all their item records
- **AND** the report lists the collapse

### Requirement: References to merged outfits follow the survivor

The migration SHALL re-point notifications, selfie confirms, preview feedback, previews, item history and the outfit IDs in trip days to the survivor, keeping the newest row where a unique key would collide. It SHALL keep the newest outfit performance row per survivor and drop the rest for the learner to recompute. It SHALL record each old ID's new outfit, and old-ID links SHALL open the new outfit.

#### Scenario: Opening an old notification link

- **WHEN** the user opens a notification link with a pre-migration outfit ID
- **THEN** the merged outfit's page opens

#### Scenario: A trip day pointing at a merged copy

- **GIVEN** a trip whose day lists an outfit that merges into another
- **WHEN** the migration runs
- **THEN** the trip day lists the survivor

### Requirement: Laundry counts and files are unchanged by the migration

After the migration, the number of item wear records and, for every item, its wear count, wears since wash, clean count, hand-marked dirty flag, wash state and last worn date SHALL equal their values before it; each old worn outfit's item records SHALL sit on the wear it became; and every selfie, photo and inspiration file SHALL still exist. If any check fails, the migration SHALL roll back and name the rows.

#### Scenario: A mismatch stops the migration

- **WHEN** the post-migration check finds an item whose wears since wash changed
- **THEN** the migration rolls back and reports that item

### Requirement: The migration runs once in one transaction

The migration SHALL run in a single database transaction and SHALL record a finished-run marker with its conflict report in the database, so a rerun changes nothing. Its dry run SHALL execute the real migration inside a transaction that is rolled back, printing the merge groups, conflicts and checks.

#### Scenario: Dry run on a restored copy

- **WHEN** the migration runs in dry-run mode
- **THEN** no table changes
- **AND** the merge groups, conflicts and checks are printed

#### Scenario: Running it twice

- **GIVEN** a database the migration already finished on
- **WHEN** the migration runs again
- **THEN** nothing changes and notes are not joined a second time

### Requirement: Identity is unique once the merge is done

After the migration commits and its checks pass, and before writes resume, every outfit SHALL have an identity key and the database SHALL enforce one outfit per user per identity key.

#### Scenario: A duplicate after cutover

- **GIVEN** the cutover has finished
- **WHEN** any code path tries to create a second outfit with an existing identity key for the same user
- **THEN** the database refuses it
