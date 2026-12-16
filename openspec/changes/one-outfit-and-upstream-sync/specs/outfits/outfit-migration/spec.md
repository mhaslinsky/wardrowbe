## Purpose

Moves every user's existing outfits, wears, photos, notes, ratings and AI records onto the one-outfit model once, without losing data or changing laundry counts.

## ADDED Requirements

### Requirement: Existing outfits merge by identity without losing records

The migration SHALL group each user's existing outfits by identity and keep one outfit per group, moving every wear, photo, note, rating, family rating, preview, outfit performance row and AI call record from the others onto it or onto the matching wear or suggestion. It SHALL remove merged outfit rows with direct SQL deletes, never through cascades or the ORM, so no selfie or photo file is deleted.

#### Scenario: Lookbook template and its worn copy

- **GIVEN** a lookbook outfit holding a photo and its worn copy holding the Nov 24 wear
- **WHEN** the migration runs
- **THEN** one outfit remains with the Nov 24 wear and the photo
- **AND** the photo file is still on disk

### Requirement: Every old record lands on the row it describes

The migration SHALL turn each dated suggestion into a suggestion record and each worn copy into a wear. Comfort and style ratings, modification notes and wore-instead items SHALL move to their wear, and a comment on an unworn rejected outfit to its suggestion. Undated inspiration and external outfits SHALL become outfits with no suggestion, keeping their source payload on the outfit.

#### Scenario: An undated inspiration outfit

- **GIVEN** an inspiration outfit with no date and an image in its payload
- **WHEN** the migration runs
- **THEN** it is an outfit with its payload and image kept
- **AND** it has no suggestion record

### Requirement: Old statuses map onto the new suggestion statuses

The migration SHALL map pending and sent to suggested, viewed to viewed, rejected to not today, skipped to skipped and expired to expired. Accepted SHALL map to worn when worn, else to viewed if dated today or later and expired if earlier, and SHALL mark the outfit saved. Any unworn suggestion dated before the run SHALL become expired.

#### Scenario: An old accepted suggestion never worn

- **GIVEN** a suggestion for Nov 2 that was accepted and never worn
- **WHEN** the migration runs in December
- **THEN** its suggestion status is expired
- **AND** its outfit is saved

### Requirement: Merge conflicts resolve by fixed rules and are reported

When merged outfits disagree, the migration SHALL keep the non-null rating whose feedback row was created last, breaking ties by the newest outfit; join notes with their dates; keep the newest preview and newest family rating per person; and set never-suggest only when a row was rejected, none was worn and the kept rating is not 4 or 5. It SHALL list every conflict, including each rating choice, for the user.

#### Scenario: Two ratings in one group

- **GIVEN** two outfits in one group whose feedback rows were created on Oct 1 with rating 2 and on Nov 1 with rating 5
- **WHEN** the migration runs
- **THEN** the merged outfit is rated 5
- **AND** the conflict appears in the report

#### Scenario: A rejected outfit later worn

- **GIVEN** a group with one rejected suggestion and one worn copy
- **WHEN** the migration runs
- **THEN** the merged outfit is not marked never-suggest

### Requirement: Same-day wears in a group collapse to one

When two outfits in one group were worn on the same local day, the migration SHALL make one wear for that day and link every item record of both to it, deleting no item record, and SHALL report the collapse. Wears of different outfits on one day SHALL be kept and reported.

#### Scenario: Template and copy both marked worn on Nov 24

- **GIVEN** two outfits in one group, each with a Nov 24 wear
- **WHEN** the migration runs
- **THEN** the merged outfit has one Nov 24 wear holding all their item records
- **AND** the report lists the collapse

### Requirement: References to merged outfits follow the survivor

The migration SHALL re-point every reference to a merged outfit at its survivor, including notifications, selfie confirms, preview feedback, item history, outfit performance rows and the outfit IDs stored in trip days, and SHALL record which new outfit each old outfit ID became. Links that carry an old outfit ID SHALL open the new outfit.

#### Scenario: Opening an old notification link

- **WHEN** the user opens a notification link with a pre-migration outfit ID
- **THEN** the merged outfit's page opens

#### Scenario: A trip day pointing at a merged copy

- **GIVEN** a trip whose day lists an outfit that merges into another
- **WHEN** the migration runs
- **THEN** the trip day lists the survivor

### Requirement: Laundry counts and files are unchanged by the migration

After the migration, the number of item wear records and, for every item, its wear count, wears since wash, clean count, hand-marked dirty flag, wash state and last worn date SHALL equal their values before it; each old worn outfit's item records SHALL sit on the wear it became; and every selfie and photo file SHALL still exist. If any check fails, the migration SHALL roll back and name the rows.

#### Scenario: A mismatch stops the migration

- **WHEN** the post-migration check finds an item whose wears since wash changed
- **THEN** the migration rolls back and reports that item

### Requirement: The migration runs once in one transaction

The migration SHALL run in a single database transaction and SHALL leave a marker when it finishes, so a rerun changes nothing. Its dry run SHALL execute the real migration inside a transaction that is rolled back, printing the merge groups, conflicts and checks.

#### Scenario: Dry run on a restored copy

- **WHEN** the migration runs in dry-run mode
- **THEN** no table changes
- **AND** the merge groups, conflicts and checks are printed

#### Scenario: Running it twice

- **GIVEN** a database the migration already finished on
- **WHEN** the migration runs again
- **THEN** nothing changes and notes are not joined a second time

### Requirement: Identity is unique once the merge is done

After the migration commits and its checks pass, and before writes resume, the database SHALL enforce one outfit per user per identity key.

#### Scenario: A duplicate after cutover

- **GIVEN** the cutover has finished
- **WHEN** any code path tries to create a second outfit with an existing identity key for the same user
- **THEN** the database refuses it
