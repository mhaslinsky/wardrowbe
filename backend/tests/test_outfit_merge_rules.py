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
