## Purpose

Moves every user's existing outfits, wears, photos, notes, ratings and AI records onto the one-outfit model once, without losing data or changing laundry counts.

## ADDED Requirements

### Requirement: Existing outfits merge by identity without losing records

The migration SHALL group each user's existing outfits by identity and keep one outfit per group, moving every wear, photo, note, rating, family rating, preview and AI call record from the others onto it or onto the matching wear or suggestion. It SHALL NOT delete any of these records through cascades.

#### Scenario: Lookbook template and its worn copy

- **GIVEN** a lookbook outfit holding a photo and its worn copy holding the Nov 24 wear
- **WHEN** the migration runs
- **THEN** one outfit remains with the Nov 24 wear and the photo

### Requirement: Merge conflicts resolve by fixed rules and are reported

When merged outfits disagree, the migration SHALL keep the newest non-null rating, join notes with their dates, keep the newest preview and the newest family rating per person, set never-suggest only if no merged outfit was later worn or accepted, and SHALL list every conflict for the user.

#### Scenario: Two ratings in one group

- **GIVEN** two outfits in one group rated 2 on Oct 1 and 5 on Nov 1
- **WHEN** the migration runs
- **THEN** the merged outfit is rated 5
- **AND** the conflict appears in the report

### Requirement: Laundry counts are unchanged by the migration

After the migration, the number of item wear records, every item's wear count and every item's wash state SHALL equal their values before it. If any differs, the migration SHALL fail and leave the database as it was.

#### Scenario: A mismatch stops the migration

- **WHEN** the post-migration check finds an item whose wear count changed
- **THEN** the migration rolls back and reports that item

### Requirement: Old outfit IDs keep resolving

The migration SHALL record which new outfit each old outfit ID became, and links that carry an old outfit ID, such as notification links, SHALL open the new outfit.

#### Scenario: Opening an old notification link

- **WHEN** the user opens a notification link with a pre-migration outfit ID
- **THEN** the merged outfit's page opens

### Requirement: The migration can be rehearsed

The migration SHALL offer a dry run that changes nothing and prints the groups it would merge, the conflicts and the invariant checks.

#### Scenario: Dry run on a restored copy

- **WHEN** the migration runs in dry-run mode
- **THEN** no table changes
- **AND** the merge groups, conflicts and checks are printed
