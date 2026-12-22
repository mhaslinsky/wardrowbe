"""Joins a group's notes and unmoved comments, for step 4.3."""

from zoneinfo import ZoneInfo

from app.services.outfit_notes import split_note_date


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
    """Join notes that may already be joined: each note once, oldest member first.

    A single distinct text is returned as it was written.
    """
    members = sorted(members, key=lambda row: row.created_at)
    written = [row.notes for row in members if row.notes and row.notes.strip()]
    if len({text.strip() for text in written}) == 1:
        return written[0]
    notes: dict[str, tuple] = {}
    for row in members:
        for written_at, body, lines in _notes_of(row):
            if body:
                notes.setdefault(body, (written_at, "\n".join(lines).rstrip()))
    if not notes:
        return None
    if len(notes) == 1:
        return next(iter(notes.values()))[1]
    return "\n".join(
        text if written_at is None else _dated(written_at, text, zone)
        for written_at, text in notes.values()
    )


def _notes_of(row) -> list[tuple]:
    """Split a row's notes into (date to add, text without its date, stored lines).

    A dated line starts a note and the undated lines after it belong to it.
    """
    found, dated = [], None
    for line in (row.notes or "").splitlines():
        written_on, body = split_note_date(line)
        if written_on:
            dated = [body], [line]
            found.append(dated)
        elif dated:
            dated[0].append(line)
            dated[1].append(line)
        elif body:
            found.append(([body], [body], row.created_at))
    return [
        (rest[0] if rest else None, "\n".join(bodies).strip(), lines)
        for bodies, lines, *rest in found
    ]
