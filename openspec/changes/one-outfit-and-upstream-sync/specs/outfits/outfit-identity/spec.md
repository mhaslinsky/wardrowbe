## Purpose

Decides when two sets of clothing pieces are the same outfit, using per-user settings for which clothing types count toward identity.

## ADDED Requirements

### Requirement: Identity comes from counting pieces

Two sets of pieces belonging to one user SHALL be the same outfit when their pieces of counting clothing types are the same items, regardless of order. Pieces of other types ride along and SHALL NOT affect identity, even when the counting pieces alone do not make a complete outfit. A set whose pieces include no counting piece SHALL use every piece as its identity. An outfit with no pieces at all SHALL be identified by its own record and SHALL never merge with another.

#### Scenario: Different socks, same outfit

- **GIVEN** socks do not count toward identity
- **WHEN** an outfit with the same shirt, pants and shoes but different socks is saved
- **THEN** it resolves to the existing outfit

#### Scenario: Different shoes, different outfit

- **GIVEN** shoes count toward identity
- **WHEN** an outfit with the same shirt and pants but different shoes is saved
- **THEN** it resolves to a different outfit

#### Scenario: Sock swap on an outfit with no top

- **GIVEN** an outfit made of jeans, grey socks and boots, with no top
- **WHEN** the same jeans and boots are saved with black socks
- **THEN** it resolves to the same outfit

#### Scenario: Only ride-along pieces

- **GIVEN** a set made only of a belt and a watch
- **WHEN** its identity is resolved
- **THEN** both pieces decide which outfit it is

#### Scenario: Two inspiration imports with no matched items

- **GIVEN** two inspiration outfits, neither with any matched item
- **WHEN** their identity is resolved
- **THEN** they stay two separate outfits

### Requirement: Users choose which clothing types count

Each user SHALL be able to set, per clothing type in Settings, whether that type counts toward outfit identity. Without a user setting, a type SHALL follow its vocabulary role: full_body, base_top, mid_layer, suit, outer_layer, bottom, legwear and footwear count; socks, neckwear, accessory and underwear ride along. A type with no known role SHALL count. The types with the roles base_top, bottom, suit, full_body and footwear SHALL always count, whatever the setting says.

#### Scenario: Making belts count

- **WHEN** a user turns on "counts toward the outfit" for belts
- **THEN** two outfits that differ only by belt are different outfits from then on

#### Scenario: A tie rides along by default

- **GIVEN** a user who never changed the setting for ties
- **WHEN** two outfits differ only by tie
- **THEN** they are the same outfit

#### Scenario: A new clothing type with no role

- **WHEN** a clothing type is added that has no identity setting and no known role
- **THEN** pieces of that type count toward identity

### Requirement: The new upstream clothing types have identity defaults

The clothing types ported from upstream SHALL have these roles: leggings and overalls bottom; camisole, bodysuit and sweatshirt base_top; poncho outer_layer; heels and flats footwear; watch accessory. All of them SHALL count toward identity by default except watch, which SHALL ride along.

#### Scenario: Swapping a watch

- **GIVEN** a user with default identity settings
- **WHEN** the same dress and heels are saved with a different watch
- **THEN** it resolves to the existing outfit

#### Scenario: Swapping flats for heels

- **GIVEN** a user with default identity settings
- **WHEN** the same dress is saved with flats instead of heels
- **THEN** it resolves to a different outfit

### Requirement: Changing a setting regroups from wear records

When a user changes which types count, the system SHALL recompute every outfit's identity, using each wear's recorded items for worn outfits and the stored pieces for unworn ones, and SHALL merge or split outfits so each wear sits on the outfit matching what was worn. This, buying a considered piece and changing an item's type are the only changes allowed to move wears off a worn or rated outfit. The system SHALL report every merge and split a settings change makes. A purchase reports the combined outfits; what else it moved is logged.

A piece not owned yet always counts. When the user buys it, the system SHALL combine the outfits that hold it with those that now have the same counting pieces, in the same transaction, and the combined outfit SHALL include the piece, in place of one of its type that does not count, except for loose accessories.

#### Scenario: Turning a type on splits an outfit

- **GIVEN** one outfit with two wears that used different belts
- **WHEN** the user makes belts count
- **THEN** the wears end up on two outfits, one per belt
- **AND** the user sees which outfit was split

#### Scenario: Buying a belt combines two outfits

- **GIVEN** an outfit of a shirt, chinos and boots, and another of the same pieces with a considered belt
- **WHEN** the user buys the belt, which does not count
- **THEN** one outfit remains, holding the belt, with the newest rating and both notes

#### Scenario: Unworn outfit re-keys from its pieces

- **GIVEN** an unworn saved outfit with a belt
- **WHEN** the user makes belts count
- **THEN** the outfit's identity includes the belt
- **AND** no wear moves

### Requirement: A split keeps the outfit's own data on the original

When regrouping splits an outfit, the outfit whose identity matches its own stored pieces SHALL keep the rating, notes, never-suggest mark, suggestions and photos not tied to a wear. Wears and their photos SHALL move to the outfit matching their items, found or created unrated, except when an item's type change causes the split.

#### Scenario: Rating stays with the original

- **GIVEN** an outfit rated 5 whose stored pieces include the brown belt, with one wear using a black belt
- **WHEN** the user makes belts count
- **THEN** the brown-belt outfit keeps the rating of 5
- **AND** the black-belt wear and its photo move to an unrated outfit

### Requirement: A type change across the counting line regroups the item's outfits
When an item's type changes, by the person or by the tagger, and whether it counts toward the outfit changes with it, the system SHALL regroup the outfits that hold the item in the same transaction as the change. A change that does not cross that line SHALL plan nothing. When the locks are busy, an edit SHALL save nothing; the tagger SHALL retry without repeating the analysis, and on its last try SHALL save the other tags and leave the type.

#### Scenario: The tagger names a belt
- **WHEN** an unknown item in a worn outfit is tagged as a belt
- **THEN** that outfit is regrouped under the belt's key

### Requirement: A split from a type change keeps the outfit's values on each side

When an item's type change splits an outfit, each new outfit SHALL start with the source's rating and rating time, the person's own note lines, its family ratings with their dates and its never-suggest mark. Wears that join an existing outfit SHALL follow the merge rules. A side that ends marked never-suggest SHALL have no open suggestion for today or later. A copied mark SHALL afterwards follow the ordinary rule: a later wear or a 4 or 5 rating on that side clears it.

#### Scenario: Socks turn out to be shoes

- **GIVEN** an outfit rated 2 with a note, worn once with each of two pairs of socks
- **WHEN** one pair's type changes to shoes
- **THEN** both outfits are rated 2 and carry the note
- **AND** changing the type back leaves one outfit with the note once

### Requirement: A merge keeps the newest rating and the latest decision on Never

When regrouping merges outfits, the system SHALL keep the rating with the newest rating time, join notes with their dates, take display fields from the most recently updated member, and move photos, suggestions, previews and family ratings to the merged outfit. The newest never-suggest mark among the members SHALL carry over only when it was set after every wear of the merged outfit was logged, and after the winning rating was set if that rating is 4 or 5.

#### Scenario: Never on one member, a later wear on another

- **GIVEN** an unworn outfit marked never-suggest and a worn, unrated outfit whose wear was logged after that mark, which merge when belts stop counting
- **WHEN** the regroup runs
- **THEN** the merged outfit is not marked never-suggest

#### Scenario: Never set after the last wear

- **GIVEN** a worn outfit and another outfit marked never-suggest after that wear was logged, which merge when belts stop counting
- **WHEN** the regroup runs
- **THEN** the merged outfit is marked never-suggest

### Requirement: Same-day wears collapse when outfits merge

When regrouping merges outfits that each have a wear on the same local day, the system SHALL collapse them into one wear that keeps every item record, joins their notes and keeps the newest comfort and style values, and SHALL report the collapse.

#### Scenario: Two same-day wears merge

- **GIVEN** two outfits, each with a wear on Mar 3, that become one outfit when belts stop counting
- **WHEN** the regroup runs
- **THEN** the merged outfit has one wear on Mar 3 holding both wears' item records
- **AND** the report lists the collapsed wear
