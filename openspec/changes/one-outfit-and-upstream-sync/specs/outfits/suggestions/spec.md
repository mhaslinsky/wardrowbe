## Purpose

Tracks each AI suggestion as a dated record linking an outfit to a day, with that day's context and status, and decides which outfits may be suggested again.

## ADDED Requirements

### Requirement: A suggestion is a dated link to an outfit

Each AI suggestion SHALL be recorded with its outfit, the date it was for, that day's weather, occasion and reasoning, the AI call that produced it, and a status of suggested, worn, not today, swapped or expired. Suggestions SHALL NOT be deleted automatically.

#### Scenario: Suggestion kept after its day

- **GIVEN** a suggestion for Dec 10 that the user never answered
- **WHEN** Dec 11 arrives
- **THEN** the suggestion's status is expired
- **AND** its outfit can still be rated

### Requirement: "Not today" affects only that day

Dismissing a suggestion with "Not today" SHALL set only that suggestion's status and SHALL NOT stop the outfit from being suggested on another day.

#### Scenario: Too warm today

- **WHEN** the user picks "Not today" on a sweater outfit
- **THEN** that suggestion's status is not today
- **AND** the outfit can be suggested again on a cooler day

### Requirement: "Never" bans the outfit until the user takes it back

Dismissing with "Never" SHALL mark the outfit as never-suggest. Rating it 1 or 2 stars SHALL also mark it. Wearing it or rating it 4 or 5 stars SHALL clear the mark.

#### Scenario: Never, then worn anyway

- **GIVEN** an outfit marked never-suggest
- **WHEN** the user logs a wear of it
- **THEN** the outfit can be suggested again

### Requirement: Rating bands decide re-suggestion

The system SHALL suggest only outfits that are not marked never-suggest and are unrated or rated 4 or 5. An outfit rated 3 SHALL be suggested only when no eligible outfit fits the day. This check SHALL run on the resolved outfit, so a generated set that differs only in ride-along pieces from a banned outfit is not suggested.

#### Scenario: A rejected outfit with new socks

- **GIVEN** an outfit marked never-suggest
- **WHEN** the AI proposes the same counting pieces with different socks
- **THEN** the proposal is not shown to the user

#### Scenario: Three stars as a fallback

- **GIVEN** the only outfits that fit tomorrow's weather are rated 3
- **WHEN** suggestions are generated for tomorrow
- **THEN** a 3-star outfit may be suggested

### Requirement: Swapping a counting piece before wearing moves to the other outfit

When the user swaps a counting piece on a suggestion before wearing it, the system SHALL resolve the new set to its outfit, log any wear there, and mark the original suggestion as swapped. A ride-along swap SHALL keep the same outfit and change only that wear's items.

#### Scenario: Swapping the shoes on today's suggestion

- **WHEN** the user swaps the shoes on today's suggestion and marks it worn
- **THEN** the wear is on the outfit with the new shoes
- **AND** the original suggestion's status is swapped
