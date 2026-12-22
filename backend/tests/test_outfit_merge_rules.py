"""Rules the migration and the outfit merge service share."""

from dataclasses import dataclass
from datetime import UTC, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from app.models.outfit import OutfitSource
from app.services.outfit_migration.external_payload import FIELDS
from app.services.outfit_migration.fields import _source_payload, preview_has_files
from app.services.outfit_migration.merged_payloads import kept_payload
from app.services.outfit_migration.notes import joined_lines
from tests.outfit_migration_helpers import write_file

ZONE = ZoneInfo("America/New_York")


@dataclass
class Row:
    notes: str | None
    created_at: datetime = datetime(2026, 2, 2, 3, tzinfo=UTC)


@pytest.mark.parametrize(
    ("notes", "expected"),
    [
        ((None, "  "), None),
        (("Runs tight", "Runs tight"), "Runs tight"),
        (("2026-01-05: Too warm", "Too warm"), "2026-01-05: Too warm"),
        (("2026-01-05: Too warm",), "2026-01-05: Too warm"),
        (
            ("2026-01-05: Too warm\nIn the sun\n\nand indoors", "Runs tight"),
            "2026-01-05: Too warm\nIn the sun\n\nand indoors\n2026-02-01: Runs tight",
        ),
        (
            ("2026-01-05: Too warm\nIn the sun", "2026-01-09: Too warm\nIn the sun"),
            "2026-01-05: Too warm\nIn the sun",
        ),
        (
            ("2026-01-05: Too warm\nIn the sun", "2026-01-09: Too warm"),
            "2026-01-05: Too warm\nIn the sun\n2026-01-09: Too warm",
        ),
        (("2026-01-05: ", "Runs tight"), "Runs tight"),
        (("2026-01-05: ",), "2026-01-05: "),
        (
            ("2026-13-45: Not a day", "Runs tight"),
            "2026-02-01: 2026-13-45: Not a day\n2026-02-01: Runs tight",
        ),
    ],
    ids=[
        "none",
        "one-line",
        "same-note-dated-once",
        "one-dated-alone",
        "lines-stay-under-their-date",
        "same-long-note-once",
        "shorter-note-is-another",
        "empty-body-beside-another",
        "one-note-as-written",
        "impossible-date-is-text",
    ],
)
def test_joined_lines_keeps_each_note_once_and_in_shape(notes, expected):
    assert joined_lines([Row(text) for text in notes], ZONE) == expected


@pytest.mark.parametrize(
    ("written", "expected"),
    [(("front.jpg", "side.jpg"), True), (("front.jpg",), False)],
    ids=["all-files", "one-missing"],
)
def test_a_preview_grouped_by_angle_is_usable_only_with_every_file(tmp_path, written, expected):
    for path in written:
        write_file(tmp_path, path)
    paths = {"front": {"image_path": "front.jpg"}, "side": {"image_path": "side.jpg"}}
    assert preview_has_files(paths, tmp_path) is expected


def row(notes, day):
    return Row(notes, datetime(2026, 2, day, 17, tzinfo=UTC))


def joined(*rows):
    return joined_lines(list(rows), ZONE)


def test_undated_text_of_one_outfit_is_one_block_kept_as_written():
    assert joined(row("Great for work\n\nWear with boots", 1), row("Too warm", 2)) == (
        "2026-02-01: Great for work\n\nWear with boots\n2026-02-02: Too warm"
    )


def test_blocks_are_the_same_only_when_their_whole_text_is():
    assert joined(
        row("Great for work\nWear with boots", 1), row("Too warm\nWear with boots", 2)
    ) == ("2026-02-01: Great for work\nWear with boots\n2026-02-02: Too warm\nWear with boots")


def test_the_dated_copy_of_a_block_wins_over_the_undated_one():
    assert (
        joined(
            row("Too warm\nin the sun", 1),
            row("2026-01-20: Too warm\nin the sun", 2),
            row("Boxy", 3),
        )
        == "2026-01-20: Too warm\nin the sun\n2026-02-03: Boxy"
    )


def test_blocks_are_ordered_by_their_own_date_else_their_outfits():
    assert joined(row("Boxy", 2), row("2026-03-01: Later\n2026-01-01: Early", 3)) == (
        "2026-01-01: Early\n2026-02-02: Boxy\n2026-03-01: Later"
    )


def test_joining_twice_gives_the_same_text_as_joining_once():
    first, second = row("Great for work\n\nWear with boots", 1), row("Too warm\nWear with boots", 2)
    once = joined(first, second)

    assert joined(row(once, 3)) == once
    assert joined(row(once, 3), first, second) == once


LOOK = {"title": "Look"}
AGENT = {"notes": "agent words", "name": "Sunday", "style_notes": None}
LEFT = {"notes": "agent words", "name": "Sunday"}


def payload_row(**fields):
    empty = {
        "source": OutfitSource.external,
        "ai_raw_response": None,
        "source_payload": None,
        "image_path": None,
        **dict.fromkeys(FIELDS),
    }
    return SimpleNamespace(**{**empty, **fields})


def imported(payload=LOOK):
    return SimpleNamespace(payload=payload, image_path=None)


BOTH = {"inspiration": LOOK, "created_by": "inspiration", **AGENT}


@pytest.mark.parametrize(
    ("row_fields", "survivor_fields", "imports", "expected"),
    [
        (
            {"source_payload": BOTH},
            {},
            [imported()],
            {"source_payload": LEFT | {"created_by": "inspiration"}},
        ),
        (
            {"ai_raw_response": BOTH},
            {},
            [imported()],
            {"ai_raw_response": LEFT | {"created_by": "inspiration"}},
        ),
        (
            {"source_payload": BOTH},
            {"source_payload": {"inspiration": LOOK}},
            [],
            {"source_payload": LEFT | {"created_by": "inspiration"}},
        ),
        (
            {"source_payload": {"inspiration": LOOK, "created_by": "inspiration"}},
            {},
            [imported()],
            {},
        ),
        (
            {"source": OutfitSource.manual, "ai_raw_response": {"inspiration": LOOK}},
            {},
            [imported()],
            {},
        ),
        (
            {
                "source_payload": {"notes": "stored"},
                "ai_raw_response": {"inspiration": LOOK, "tip": "raw"},
            },
            {},
            [imported()],
            {"source_payload": {"notes": "stored"}, "ai_raw_response": {"tip": "raw"}},
        ),
        ({"source_payload": BOTH}, {"source_payload": BOTH}, [], {}),
        (
            {"source_payload": {"notes": "mine", "name": "Sunday"}},
            {"source_payload": {"notes": "other", "name": "Sunday"}},
            [],
            {"source_payload": {"notes": "mine"}},
        ),
        (
            {"source_payload": {"inspiration": LOOK}},
            {},
            [],
            {"source_payload": {"inspiration": LOOK}},
        ),
        # A legacy inspiration has no stored payload: its columns are the wearer's.
        (
            {"ai_raw_response": {"inspiration": LOOK}, "name": "Inspiration", "notes": "mine"},
            {},
            [imported()],
            {},
        ),
        (
            {"name": "Sunday", "notes": "agent words"},
            {},
            [],
            {"source_payload": LEFT},
        ),
        (
            {"ai_raw_response": {"inspiration": LOOK, "notes": "agent words"}},
            {},
            [imported()],
            {"ai_raw_response": {"notes": "agent words"}},
        ),
    ],
    ids=[
        "own-import-holds-inspiration-only",
        "raw-beside-an-import",
        "survivor-payload-holds-inspiration-only",
        "only-the-marker-is-left",
        "repeat-import",
        "both-columns",
        "everything-held",
        "same-key-other-value",
        "no-import",
        "legacy-inspiration-with-a-note",
        "agent-row-rebuilt",
        "authored-keys-in-the-response",
    ],
)
def test_a_holder_covers_only_the_values_it_holds(row_fields, survivor_fields, imports, expected):
    survivor = payload_row(**survivor_fields)
    assert kept_payload(payload_row(**row_fields), survivor, (), imports) == expected


def test_an_agent_outfit_keeps_its_fields_beside_a_linked_import():
    survivor = payload_row(id=1, name="Sunday", notes="agent words")
    linked = SimpleNamespace(id=2, outfit_id=1, payload=LOOK)

    payload = _source_payload(survivor, [linked])

    assert (payload["name"], payload["notes"], payload["inspiration"]) == (
        "Sunday",
        "agent words",
        LOOK,
    )


def test_a_joined_note_keeps_the_blank_lines_between_its_blocks():
    written = "2026-01-05: Too warm\n\n\n2026-01-09: Boxy"
    once = joined(row(written, 1), row("Runs tight", 2))

    assert once == "2026-01-05: Too warm\n\n\n2026-01-09: Boxy\n2026-02-02: Runs tight"
    assert joined(row(once, 3), row(written, 1), row("Runs tight", 2)) == once
