## Purpose

Decides when two sets of clothing pieces are the same outfit, using per-user settings for which clothing types count toward identity.

## ADDED Requirements

### Requirement: Identity comes from counting pieces

Two sets of pieces belonging to one user SHALL be the same outfit when their pieces of counting clothing types are the same items, regardless of order. Pieces of other types ride along and SHALL NOT affect identity.

#### Scenario: Different socks, same outfit

- **GIVEN** socks do not count toward identity
- **WHEN** an outfit with the same shirt, pants and shoes but different socks is saved
- **THEN** it resolves to the existing outfit

#### Scenario: Different shoes, different outfit

- **GIVEN** shoes count toward identity
- **WHEN** an outfit with the same shirt and pants but different shoes is saved
- **THEN** it resolves to a different outfit

### Requirement: Users choose which clothing types count

Each user SHALL be able to set, per clothing type in Settings, whether that type counts toward outfit identity. The defaults SHALL be: tops, layers, bottoms, full-body pieces and shoes count; socks, belts, watch bands, underwear and accessories do not. A clothing type with no setting SHALL count.

#### Scenario: Making belts count

- **WHEN** a user turns on "counts toward the outfit" for belts
- **THEN** two outfits that differ only by belt are different outfits from then on

#### Scenario: A new clothing type with no setting

- **WHEN** a clothing type is added that has no identity setting
- **THEN** pieces of that type count toward identity

### Requirement: Identity falls back to all pieces when the counting set is incomplete

When an outfit's counting pieces include neither a top and a bottom nor a full-body piece, identity SHALL use every piece in the outfit.

#### Scenario: Shoes-and-pants only outfit

- **GIVEN** an outfit made of jeans, socks and boots, with no top
- **WHEN** its identity is resolved
- **THEN** all three pieces, socks included, decide which outfit it is

### Requirement: Changing a setting regroups from wear records

When a user changes which types count, the system SHALL regroup that user's outfits using each wear's recorded items, merging or splitting outfits so every wear stays attached to an outfit matching what was worn, and SHALL report the outfits it merged or split.

#### Scenario: Turning a type on splits an outfit

- **GIVEN** one outfit with two wears that used different belts
- **WHEN** the user makes belts count
- **THEN** the wears end up on two outfits, one per belt
- **AND** the user sees which outfit was split
