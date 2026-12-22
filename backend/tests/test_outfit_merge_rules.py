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
        (
            ("2026-01-05: Too warm\nRoll the sleeves", "Too warm\n2026-01-09: Roll the sleeves"),
            "2026-01-05: Too warm\n2026-02-01: Roll the sleeves",
        ),
    ],
    ids=["none", "one-line", "already-dated"],
)
def test_joined_lines_keeps_each_line_once_and_dates_it_once(notes, expected):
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
