"""Gives outfits that tests build an identity key, and no outfit that the app builds."""

import sys
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from uuid import uuid4

from sqlalchemy import event

from app.models.outfit import Outfit

TESTS = Path(__file__).resolve().parent
_suspended = ContextVar("outfit_keys_suspended", default=False)


def _built_by_a_test() -> bool:
    frame = sys._getframe(2)
    # Past SQLAlchemy's own frames and the constructor it generates as "<string>".
    while frame and (
        frame.f_code.co_filename == "<string>" or "sqlalchemy" in frame.f_code.co_filename
    ):
        frame = frame.f_back
    # A test that calls the Studio writer directly builds the outfit too: the routes always key.
    if frame is not None and frame.f_code.co_name == "create_from_scratch":
        frame = frame.f_back
    return frame is not None and Path(frame.f_code.co_filename).is_relative_to(TESTS)


@event.listens_for(Outfit, "init")
def _key_a_test_outfit(_target, _args, kwargs):
    if "identity_key" not in kwargs and not _suspended.get() and _built_by_a_test():
        kwargs["identity_key"] = str(uuid4())


@contextmanager
def suspended():
    """For tests of the data migration, whose rows have no key until it runs."""
    token = _suspended.set(True)
    try:
        yield
    finally:
        _suspended.reset(token)
