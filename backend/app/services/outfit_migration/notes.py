"""Joins a group's notes and unmoved comments, for step 4.3."""

import re
from zoneinfo import ZoneInfo

_DATED = re.compile(r"\s*\d{4}-\d{2}-\d{2}: (.*)")


def joined_notes(survivor_id, members, feedback, moved, zone: ZoneInfo) -> str | None:
    """One text stays as written; several are listed by date, the survivor's note first."""
    entries = []
    for row in members:
        if row.notes and row.notes.strip():
            entries.append((row.id != survivor_id, row.created_at, row.id, 0, row.notes))
        answer = feedback.get(row.id)
        if answer and answer.id not in moved and answer.comment and answer.comment.strip():
            written_at = answer.comment_updated_at or answer.created_at
            entries.append((True, written_at, row.id, 1, answer.comment))

    lines = {}
    for _not_first, written_at, _row_id, _kind, text in sorted(entries):
        lines.setdefault(text.strip(), (written_at, text))
    if not lines:
        return None
    if len(lines) == 1:
        return next(iter(lines.values()))[1]
    return "\n".join(_dated(written_at, text, zone) for text, (written_at, _raw) in lines.items())


def _dated(written_at, text: str, zone: ZoneInfo) -> str:
    return f"{written_at.astimezone(zone).date().isoformat()}: {text}"


def joined_lines(members, zone: ZoneInfo) -> str | None:
    """Join notes that may already be joined: each line once, in the order of the members."""
    lines: dict[str, tuple] = {}
    for row in members:
        for line in (row.notes or "").splitlines():
            if dated := _DATED.match(line):
                lines.setdefault(dated[1].strip(), (None, line))
            elif line.strip():
                lines.setdefault(line.strip(), (row.created_at, line.strip()))
    if len(lines) == 1:
        return next(iter(lines.values()))[1]
    return (
        "\n".join(
            line if written_at is None else _dated(written_at, line, zone)
            for written_at, line in lines.values()
        )
        or None
    )
