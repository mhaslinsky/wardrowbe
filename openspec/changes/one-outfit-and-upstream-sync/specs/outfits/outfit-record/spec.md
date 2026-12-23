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

- **GIVEN** an outfit rated 2 and not marked never-suggest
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

Once an outfit has a wear or a rating, the system SHALL NOT change which identity pieces it holds, except by regrouping after an identity settings change or an item's type change. Changing one SHALL resolve to a different outfit (finding or creating it), leaving the original outfit and its history unchanged. Name, notes, photos and ride-along pieces SHALL stay editable.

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

An item that appears in any wear's item records, or in any worn or rated outfit, SHALL only be archivable. Deleting any other item SHALL remove it from the unworn, unrated outfits holding it and re-resolve their identity. An outfit left with no pieces SHALL be deleted with its suggestions.

#### Scenario: Deleting socks worn as a swap

- **GIVEN** socks that were worn once as a ride-along swap and belong to no outfit
- **WHEN** the user tries to delete the socks
- **THEN** the socks can only be archived
- **AND** the wear still lists them

#### Scenario: Deleting a piece of an unworn suggestion

- **GIVEN** a hat that appears only in unworn, unrated suggested outfits and in no wear
- **WHEN** the user deletes the hat
- **THEN** the hat is gone from those outfits
- **AND** their suggestions still exist

### Requirement: An outfit that matches another after an item delete folds into it

When an item delete leaves an outfit matching an existing one, the outfit SHALL fold into it, moving its suggestions, notes, photos, previews and family ratings. The outfit that already had those pieces SHALL keep its own display fields. An outfit that held the item SHALL lose its preview. The newest never-suggest mark of the two SHALL carry over only when it was set after every wear of the combined outfit was logged, and after the winning rating was set if that rating is 4 or 5. An outfit that folds into no other SHALL lose its never-suggest mark only when its main pieces change.

#### Scenario: A later rating clears the mark in a fold

- **GIVEN** an unworn outfit marked never-suggest that, after a deleted piece, matches an outfit rated 5 after that mark was set
- **WHEN** the fold runs
- **THEN** the receiving outfit is not marked never-suggest

#### Scenario: A later wear clears the mark in a fold

- **GIVEN** an unworn outfit marked never-suggest that, after a deleted piece, matches an unrated outfit with one wear logged after that mark
- **WHEN** the fold runs
- **THEN** the worn outfit is not marked never-suggest

#### Scenario: Losing a ride-along keeps the mark

- **GIVEN** an outfit marked never-suggest that holds socks
- **WHEN** the user deletes the socks
- **THEN** the outfit is still marked never-suggest
- **AND** its preview is gone

### Requirement: Saving and deleting outfits

Saving a suggested outfit SHALL mark it saved without changing the suggestion. Deleting an outfit that has a wear SHALL be refused. Deleting any other outfit SHALL remove it with its suggestions and photos, including their files.

#### Scenario: Deleting a worn outfit

- **GIVEN** an outfit with a wear
- **WHEN** the user deletes it
- **THEN** the delete is refused and the outfit is unchanged

### Requirement: Trying pieces on does not add an outfit to the person's lists

Trying on pieces that have no outfit SHALL create the one record for them, marked as a try, without saving it or drawing a picture. While a record is only a try, the system SHALL leave it out of outfit lists, similar outfits, an item's outfits and the outfit total, and reading it by ID SHALL still work. Saving, wearing, rating, planning or suggesting it SHALL make it a normal outfit that keeps its picture. A try neither tried nor drawn for seven days SHALL be deleted. A record without the mark SHALL NOT be deleted by this cleanup.

#### Scenario: Saving after trying on

- **GIVEN** a user tried on pieces and drew a picture
- **WHEN** they save those pieces as an outfit
- **THEN** the saved outfit is that record and shows the picture
- **AND** it takes the occasion chosen when saving

#### Scenario: Trying on other small pieces

- **GIVEN** a record that is only a try
- **WHEN** the same main pieces are tried with other small pieces and no picture is being drawn
- **THEN** the record holds the new small pieces

#### Scenario: Editing an outfit onto a try

- **GIVEN** a try with a picture
- **WHEN** a user edits another outfit so it has the try's main pieces
- **THEN** one outfit results, as it would without the try, and it shows the try's picture
- **AND** its card choice, name, notes, rating and Never mark do not change
- **AND** a drawing of the try that is still running lands on that outfit

#### Scenario: An abandoned try

- **GIVEN** a record that is only a try, last tried and drawn more than seven days ago
- **WHEN** the nightly cleanup runs
- **THEN** the record and its picture are deleted

#### Scenario: A try meets a real outfit

- **GIVEN** a record that is only a try and a real outfit that end with the same main pieces
- **WHEN** an item delete, a regroup or a purchase gives them those pieces
- **THEN** the try is deleted with its picture, and the real outfit is left as it would be without the try
- **AND** the preview of what will be combined does not list the try

#### Scenario: A drawing ends after its record is gone

- **GIVEN** a picture being drawn for a record
- **WHEN** the record is deleted before the drawing ends
- **THEN** the drawing is answered with "Preview changed" and leaves no file
