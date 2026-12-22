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

### Requirement: One wear per user per day, written once

The system SHALL record at most one wear per user per local day, as today. The server SHALL derive the retry key from the user and the local date, so a repeat of the same outfit and items on a logged day returns the existing wear without counting laundry again. In the app, a wear of a different outfit on a logged day SHALL be refused with the day-logged error; Home Assistant answers as its own requirement states.

#### Scenario: Double tap on Wore it

- **WHEN** Home Assistant sends "Wore it" twice for today's suggestion
- **THEN** one wear is recorded
- **AND** each item's wear count increases by one

#### Scenario: A different outfit on a logged day

- **GIVEN** a wear of one outfit logged today
- **WHEN** the user logs a wear of another outfit for today in the app
- **THEN** the app answers with the day-logged error
- **AND** no second wear is recorded

### Requirement: Undoing a wear restores laundry counts

Removing or replacing a wear SHALL remove its item records and restore each item's wear count and wash state to what it would be without that wear. When an item was washed after the wear, undo SHALL ask the user to confirm which items were washed before changing any wash record, as today.

#### Scenario: Undo today's wear

- **GIVEN** a wear logged today that made a shirt need washing
- **WHEN** the user undoes the wear
- **THEN** the shirt's wear count drops by one and it no longer needs washing

#### Scenario: Undo after a wash

- **GIVEN** a wear on Monday and a wash of the shirt on Tuesday
- **WHEN** the user undoes Monday's wear without confirming washes
- **THEN** the undo is refused until the user confirms which items were washed

### Requirement: Undo keeps the outfit's rating and photos

Undoing a wear SHALL keep the outfit's rating and SHALL keep the wear's photos on the outfit, no longer tied to a wear. The suggestion the wear came from SHALL return to suggested, except one whose pairing was deleted, which SHALL become expired.

#### Scenario: Undo a rated wear with a photo

- **GIVEN** an outfit rated 4 whose only wear came from today's suggestion and has a photo
- **WHEN** the user undoes the wear
- **THEN** the outfit is still rated 4
- **AND** the photo shows on the outfit page
- **AND** today's suggestion is suggested again

### Requirement: Photos belong to a wear

A photo of the user wearing an outfit SHALL attach to a specific wear when one is chosen, and to the outfit otherwise. The outfit card SHALL show one of its photos.

#### Scenario: Photo taken on the second wear

- **WHEN** the user adds a photo to the Dec 15 wear of an outfit
- **THEN** the photo is listed under that wear on the outfit page

### Requirement: Home Assistant keeps its behavior

Home Assistant's "Wore it" SHALL log a wear of the newest suggestion that is live for Home Assistant and return the same response fields as before. When a wear is already logged today, it SHALL answer HTTP 200 with already_logged true and the logged outfit's ID. Its today and item thumbnail routes SHALL show the outfit worn today, else that newest live suggestion.

#### Scenario: Wore it with a suggestion for today

- **GIVEN** a scheduled suggestion for today with status suggested
- **WHEN** Home Assistant calls "Wore it"
- **THEN** a wear of that suggestion's outfit is logged for today
- **AND** the suggestion's status becomes worn

#### Scenario: Wore it after another outfit was logged

- **GIVEN** a wear of a different outfit already logged today
- **WHEN** Home Assistant calls "Wore it"
- **THEN** it answers 200 with already_logged true and the logged outfit's ID
- **AND** no wear is added

### Requirement: Laundry mode per clothing type

Each user SHALL be able to set, per clothing type, whether pieces become dirty by counting wears or only when marked by hand. After the cutover, logging a wear SHALL ask Fresh or Needs wash for each worn piece of a hand-marked type.

#### Scenario: Hand-marked jeans

- **GIVEN** the cutover has run and jeans are set to mark dirty by hand
- **WHEN** the user logs a wear that includes jeans
- **THEN** the jeans do not become dirty from the wear count
- **AND** the user is asked Fresh or Needs wash for them
