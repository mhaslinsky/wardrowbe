## Purpose

Tracks each AI suggestion as a dated record linking an outfit to a day, with that day's context and status, and decides which outfits may be suggested again.

## ADDED Requirements

### Requirement: A suggestion is a dated link to an outfit

Each suggestion SHALL be recorded with its outfit, the date it was for, its origin (scheduled, on demand, pairing, external, inspiration or manual), the exact pieces proposed, that day's weather, occasion and reasoning, the AI call that produced it, when it was sent and viewed, and one status: suggested, viewed, worn, not today, skipped, swapped or expired. Suggestions SHALL NOT be deleted automatically.

#### Scenario: Viewing a suggestion

- **GIVEN** a suggestion for today with status suggested
- **WHEN** the day view shows it to the user
- **THEN** its status is viewed and its viewed time is recorded

#### Scenario: Proposed socks are kept

- **GIVEN** an AI proposal that resolves to an existing outfit but with different socks
- **WHEN** the suggestion is recorded
- **THEN** the suggestion lists the proposed socks
- **AND** the outfit's default socks are unchanged

### Requirement: The day view shows open suggestions for its selected date

The day view SHALL show the suggestions whose date is its selected date, today or tomorrow as now, and whose status is suggested or viewed.

#### Scenario: Looking at tomorrow

- **GIVEN** a suggestion for tomorrow created by the evening-before notification
- **WHEN** the user steps the day view to tomorrow
- **THEN** that suggestion is shown

### Requirement: Home Assistant offers only today's scheduled suggestions

A suggestion SHALL be live for Home Assistant when its origin is scheduled, its date is the user's local today, and its status is suggested or viewed. Home Assistant SHALL offer only live suggestions.

#### Scenario: Yesterday's suggestion is not live

- **GIVEN** a scheduled suggestion for yesterday with status viewed
- **WHEN** Home Assistant asks for today's outfit
- **THEN** that suggestion is not offered

#### Scenario: An on-demand suggestion is not live

- **GIVEN** an on-demand suggestion for today with status suggested
- **WHEN** Home Assistant asks for today's outfit
- **THEN** that suggestion is not offered

### Requirement: Unanswered suggestions expire after their day

A suggestion still suggested or viewed after its date SHALL read as expired at once, and a nightly job SHALL record the expired status on it. Its outfit SHALL stay rateable.

#### Scenario: Suggestion kept after its day

- **GIVEN** a suggestion for Dec 10 that the user never answered
- **WHEN** Dec 11 arrives
- **THEN** the suggestion's status is expired
- **AND** its outfit can still be rated

### Requirement: The migration turns old dated outfits into suggestions

The migration SHALL give every old outfit row exactly one bucket and report the count of each. Each old suggestion and planned Studio look SHALL become a suggestion under the old row's ID on its surviving outfit. A worn copy, an undated outfit, a considering preview and an undone or skipped hand-made row SHALL NOT become a suggestion. A row that fits no bucket SHALL fail the migration.

#### Scenario: A different outfit was worn that day

- **GIVEN** an old suggestion replaced by a copy of a different outfit, worn on the suggestion's date
- **WHEN** the migration runs
- **THEN** the suggestion's status is swapped

#### Scenario: The same outfit was worn another day

- **GIVEN** an old unanswered suggestion replaced by a copy of the same outfit, worn on a later date
- **WHEN** the migration runs
- **THEN** the suggestion keeps its own status, or expired if its date has passed

#### Scenario: An undone wear

- **GIVEN** an old hand-made dated row whose wear was undone
- **WHEN** the migration runs
- **THEN** it gets no suggestion and is reported

### Requirement: "Not today" affects only that day

Dismissing a suggestion with "Not today" SHALL set only that suggestion's status and SHALL NOT stop the outfit from being suggested on another day.

#### Scenario: Too warm today

- **WHEN** the user picks "Not today" on a sweater outfit
- **THEN** that suggestion's status is not today
- **AND** the outfit can be suggested again on a cooler day

### Requirement: Wearing another outfit skips the day's other suggestions

When a wear is logged for a day, that day's other suggested or viewed suggestions SHALL become skipped. If that wear is undone, the day's skipped suggestions SHALL return to suggested, except one whose pairing was deleted, which SHALL become expired.

#### Scenario: Wearing the second option

- **GIVEN** two open suggestions for today
- **WHEN** the user logs a wear of the second one
- **THEN** the first suggestion's status is skipped

### Requirement: "Never" bans the outfit until the user takes it back

Only the "Never" action SHALL mark an outfit never-suggest, and it SHALL set that suggestion's status to not today. Wearing the outfit or rating it 4 or 5 stars SHALL clear the mark.

Marking it SHALL also set every other open suggestion of the outfit for today or later to skipped, without a response time, and SHALL empty the trip days from today on that held it. Clearing the mark SHALL NOT reopen them. An inspiration that matches the outfit SHALL link to it and record no suggestion.

#### Scenario: Never, then worn anyway

- **GIVEN** an unrated outfit marked never-suggest
- **WHEN** the user logs a wear of it
- **THEN** the outfit can be suggested again

#### Scenario: A low rating does not set Never

- **WHEN** the user rates an outfit 2 stars
- **THEN** the outfit is not marked never-suggest
- **AND** it is not suggested while the rating stays 1 or 2

### Requirement: Rating bands decide re-suggestion

The system SHALL suggest only outfits that are not marked never-suggest and are unrated or rated 4 or 5. An outfit rated 3 SHALL be suggested only when no eligible outfit fits the day. An outfit rated 1 or 2 SHALL NOT be suggested. This check SHALL run on the resolved outfit, so a generated set that differs only in ride-along pieces from a banned outfit is not suggested.

#### Scenario: A banned outfit with new socks

- **GIVEN** an outfit marked never-suggest
- **WHEN** the AI proposes the same counting pieces with different socks
- **THEN** the proposal is not shown to the user

#### Scenario: Three stars as a fallback

- **GIVEN** the only outfits that fit tomorrow's weather are rated 3
- **WHEN** suggestions are generated for tomorrow
- **THEN** a 3-star outfit may be suggested

#### Scenario: Raising a low rating restores eligibility

- **GIVEN** an outfit rated 2 and not marked never-suggest
- **WHEN** the user changes the rating to 3
- **THEN** the outfit may be suggested as a fallback

### Requirement: Swapping a counting piece before wearing moves to the other outfit

When the user swaps a counting piece on a suggestion before wearing it, the system SHALL resolve the new set to its outfit, log any wear there, and mark the original suggestion as swapped. A ride-along swap SHALL keep the same outfit and change only that wear's items.

#### Scenario: Swapping the shoes on today's suggestion

- **WHEN** the user swaps the shoes on today's suggestion and marks it worn
- **THEN** the wear is on the outfit with the new shoes
- **AND** the original suggestion's status is swapped

### Requirement: Learning reads each outfit's rating once

The learner SHALL take each outfit's rating once, count each wear with the existing weights so that a low rating balances an unliked wear, treat not today suggestions as weak negatives with their weather and occasion, take no signal from skipped, swapped or expired suggestions, and treat a never-suggest mark as a rejection.

#### Scenario: A rating is not counted per wear

- **GIVEN** an outfit rated 5 and worn three times
- **WHEN** the learner updates item-pair scores
- **THEN** the rating contributes once
- **AND** each of the three wears counts with the existing weights
