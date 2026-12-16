## Purpose

Defines what an outfit is in Wardrowbe: one record per set of identity pieces that holds its wears, photos, notes and a single rating, and how users see and rate it.

## ADDED Requirements

### Requirement: One record per outfit

The system SHALL keep exactly one outfit record per user for each outfit identity. Suggesting, saving or wearing that outfit again SHALL reuse the record instead of creating a copy.

#### Scenario: Wearing a saved outfit adds a wear, not a copy

- **WHEN** a user logs a wear of a saved outfit
- **THEN** the outfit's wear count increases by one
- **AND** no new outfit record is created

#### Scenario: The AI suggests an outfit that already exists

- **WHEN** a suggestion's pieces resolve to an existing outfit
- **THEN** the suggestion links to that outfit and no second outfit appears in the Outfits list

### Requirement: One rating per outfit

Each outfit SHALL have at most one star rating from 1 to 5, which the user MAY set, change or clear at any time, whether or not the outfit was ever worn.

#### Scenario: Rating an outfit that was never worn

- **WHEN** a user rates an unworn suggested outfit 4 stars
- **THEN** the outfit shows 4 stars
- **AND** no wear is recorded

#### Scenario: Changing a rating replaces it

- **WHEN** a user changes an outfit's rating from 2 to 5
- **THEN** the outfit has a single rating of 5

#### Scenario: Clearing a rating

- **GIVEN** an outfit rated 2
- **WHEN** the user clears the rating
- **THEN** the outfit is unrated
- **AND** it can be suggested again

### Requirement: Rate from wherever an outfit shows

The system SHALL offer the rating control on the outfit page, on outfit cards in the Outfits list and day view, and in History, for every outfit.

#### Scenario: Rating from an outfit card

- **WHEN** a user opens the rating control on an outfit card and submits 3 stars
- **THEN** the outfit's rating is 3 everywhere it appears

### Requirement: Everything about an outfit on one page

The outfit page SHALL show the outfit's pieces, every wear date, every photo, notes, the rating and the dates it was suggested.

#### Scenario: Photo and wears on the same page

- **GIVEN** an outfit worn twice with a photo on the second wear
- **WHEN** the user opens the outfit page
- **THEN** both wear dates and the photo appear on that page

### Requirement: Counting pieces freeze after a wear or rating

Once an outfit has a wear or a rating, the system SHALL NOT change which identity pieces it holds, except by regrouping after an identity settings change. Changing one SHALL resolve to a different outfit (finding or creating it), leaving the original outfit and its history unchanged. Name, notes, photos and ride-along pieces SHALL stay editable.

#### Scenario: Swapping the shoes on a worn outfit

- **WHEN** a user changes the shoes on an outfit that has a wear and saves
- **THEN** the save lands on the outfit with the new shoes
- **AND** the original outfit keeps its pieces, wears and rating

#### Scenario: Renaming a worn outfit

- **WHEN** a user renames an outfit that has a wear
- **THEN** the same outfit carries the new name

### Requirement: Outfits list shows worn, rated and saved outfits by default

The Outfits list SHALL by default show outfits that were worn, rated or saved, and SHALL offer a "To rate" filter listing unrated outfits that were only suggested. An outfit SHALL count as saved when the user created it by hand, saved it from a suggestion, studio or inspiration, or accepted it as a suggestion before the migration.

#### Scenario: An unanswered suggestion stays out of the default list

- **GIVEN** an outfit that was suggested once, never worn, rated or saved
- **WHEN** the user opens the Outfits list
- **THEN** the outfit is not in the default view
- **AND** it appears under "To rate"

### Requirement: Similar outfits are computed, not stored

The outfit page SHALL list outfits whose identity pieces differ from it by exactly one piece, computed when shown. The system SHALL NOT store outfit groups or families.

#### Scenario: A shoe swap shows as similar

- **GIVEN** two outfits with the same top and bottom and different shoes
- **WHEN** the user opens either outfit page
- **THEN** the other outfit is listed as similar

### Requirement: Deleting an item never rewrites worn or rated outfits

An item that belongs to any worn or rated outfit SHALL only be archivable, and those outfits SHALL keep it. Deleting any other item SHALL remove it from the unworn, unrated outfits holding it and re-resolve their identity; an outfit that now matches an existing outfit SHALL fold into it with its suggestions, notes and never-suggest mark, and an outfit left with no pieces SHALL be deleted with its suggestions.

#### Scenario: Deleting a worn shirt

- **GIVEN** a shirt in an outfit with a wear
- **WHEN** the user tries to delete the shirt
- **THEN** the shirt can only be archived
- **AND** the outfit still lists the shirt

#### Scenario: Deleting a piece of an unworn suggestion

- **GIVEN** a hat that appears only in unworn, unrated suggested outfits
- **WHEN** the user deletes the hat
- **THEN** the hat is gone from those outfits
- **AND** their suggestions still exist
