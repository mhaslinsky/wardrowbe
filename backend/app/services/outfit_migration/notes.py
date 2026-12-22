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
    """Join notes that may already be joined, keeping each block as it was written.

    A block is a dated line with the undated lines after it, or an outfit's undated text.
    A single distinct text is returned unchanged.
    """
    members = sorted(members, key=lambda row: row.created_at)
    written = [row.notes for row in members if row.notes and row.notes.strip()]
    if len({text.strip() for text in written}) == 1:
        return written[0]

    blocks: dict[str, tuple] = {}
    for row in members:
        outfit_day = row.created_at.astimezone(zone).date()
        for written_on, lines in _blocks((row.notes or "").rstrip("\r\n")):
            # Blank lines after a block are kept: they are what separates it from the next.
            stored = "\n".join(lines).lstrip("\n")
            first = split_note_date(lines[0])[1] if written_on else lines[0]
            whole = "\n".join(line.rstrip() for line in (first, *lines[1:])).strip()
            if not whole:
                continue
            block = (written_on or outfit_day, written_on is None, stored)
            # The dated copy wins over the undated one, then the earliest date.
            if whole not in blocks or _rank(block) < _rank(blocks[whole]):
                blocks[whole] = block
    if not blocks:
        return None
    if len(blocks) == 1:
        return next(iter(blocks.values()))[2].rstrip("\n")
    return "\n".join(
        f"{day.isoformat()}: {stored}" if undated else stored
        for day, undated, stored in sorted(blocks.values(), key=lambda block: block[0])
    ).rstrip("\n")


def _rank(block: tuple) -> tuple:
    """Lower wins between copies: dated, then earlier, then with more space after it."""
    day, undated, stored = block
    return undated, day, len(stored.rstrip("\n")) - len(stored)


def _blocks(notes: str) -> list[tuple]:
    """Split notes into (own date or None, lines) blocks."""
    blocks: list[tuple] = []
    for line in notes.splitlines():
        written_on = split_note_date(line)[0]
        if written_on or not blocks:
            blocks.append((written_on, [line]))
        else:
            blocks[-1][1].append(line)
    return blocks
