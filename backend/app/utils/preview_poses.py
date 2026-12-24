import json
from pathlib import Path
from random import choice
from typing import Literal

_POSES_PATH = Path(__file__).parent.parent / "data" / "preview_poses.json"
_DATA = json.loads(_POSES_PATH.read_text(encoding="utf-8"))

POSES: dict[str, str] = _DATA["poses"]
SURPRISE: str = _DATA["default"]
PoseSetting = Literal[(SURPRISE, *POSES)]


def stored_pose(value: object) -> str:
    """A saved setting. An unknown or missing one reads as surprise."""
    return value if isinstance(value, str) and value in POSES else SURPRISE


def pose_to_draw(setting: str, last_pose: str | None) -> str:
    """The pose for one drawing. Surprise never repeats the outfit's last one."""
    if setting != SURPRISE:
        return setting
    return choice([pose for pose in POSES if pose != last_pose])
