## Purpose

Records each time a user wears an outfit, with the exact items worn, so wear history, photos and laundry counts stay correct.

## ADDED Requirements

### Requirement: A wear records the exact items worn

Each wear SHALL record its outfit, the local date, and every item worn that day, including ride-along pieces. Laundry wear counts SHALL be updated from those items.

#### Scenario: A ride-along swap is recorded on the wear

- **GIVEN** an outfit whose default socks are grey
- **WHEN** the user logs a wear with black socks instead
- **THEN** the wear lists the black socks
- **AND** the black socks' wear count increases, not the grey socks'

### Requirement: One wear per outfit per day, written once

The system SHALL record at most one wear of an outfit per local day. A repeated request carrying the same retry key, such as a second tap of Home Assistant's "Wore it", SHALL NOT record a second wear or count laundry twice.

#### Scenario: Double tap on Wore it

- **WHEN** Home Assistant sends "Wore it" twice for today's suggestion
- **THEN** one wear is recorded
- **AND** each item's wear count increases by one

### Requirement: Undoing a wear restores laundry counts

Removing or replacing a wear SHALL remove its item records and restore each item's wear count and wash state to what it would be without that wear.

#### Scenario: Undo today's wear

- **GIVEN** a wear logged today that made a shirt need washing
- **WHEN** the user undoes the wear
- **THEN** the shirt's wear count drops by one and it no longer needs washing

### Requirement: Photos belong to a wear

A photo of the user wearing an outfit SHALL attach to a specific wear when one is chosen, and to the outfit otherwise. The outfit card SHALL show one of its photos.

#### Scenario: Photo taken on the second wear

- **WHEN** the user adds a photo to the Dec 15 wear of an outfit
- **THEN** the photo is listed under that wear on the outfit page

### Requirement: Home Assistant "Wore it" keeps its behavior

Home Assistant's "Wore it" SHALL log a wear of today's newest live suggestion for the user, return the same response fields as before the change, and refuse a second wear the same day as it does today.

#### Scenario: Wore it with a suggestion for today

- **GIVEN** a live suggestion for today
- **WHEN** Home Assistant calls "Wore it"
- **THEN** a wear of that suggestion's outfit is logged for today
- **AND** the suggestion's status becomes worn
