from app.database import Base
from app.services.outfit_references import OUTFIT_EXEMPT, OUTFIT_REFERENCES


def test_every_foreign_key_to_an_outfit_is_counted_or_exempt():
    pointing = {
        (column.table.name, column.name)
        for model_table in Base.metadata.tables.values()
        for column in model_table.columns
        for key in column.foreign_keys
        if key.column.table.name == "outfits"
    }
    listed = {
        (column.class_.__tablename__, column.key) for column in (*OUTFIT_REFERENCES, *OUTFIT_EXEMPT)
    }

    assert pointing
    assert pointing - listed == set()
