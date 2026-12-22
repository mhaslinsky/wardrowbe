"""An old external outfit's authored fields, in the shape stored in outfits.source_payload."""

# external_outfit_service.create_suggestion owns this shape.
FIELDS = ("name", "style_notes", "season", "formality", "palette", "notes")


def external_payload(row) -> dict | None:
    """The row's stored payload, else one rebuilt from its own columns; None when empty."""
    if row.source_payload:
        return row.source_payload
    response = row.ai_raw_response
    if isinstance(response, dict):
        if response.keys() & set(FIELDS):
            return response
        # A row that took in an inspiration holds the wearer's words in its columns.
        if "inspiration" in response:
            return None
    rebuilt = {field: getattr(row, field) for field in FIELDS}
    return rebuilt if any(value is not None for value in rebuilt.values()) else None
