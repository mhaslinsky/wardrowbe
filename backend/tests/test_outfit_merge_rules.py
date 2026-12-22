"""Rules the migration and the outfit merge service share."""

from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from app.services.outfit_migration.fields import preview_has_files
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
