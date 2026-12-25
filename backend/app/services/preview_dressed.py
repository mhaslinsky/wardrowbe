"""Draws an outfit from a photo of the person in clothes: new clothes first, then the stance."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

from app.models.item import ClothingItem
from app.services.image_service import ImageService, ImageVariant
from app.utils.garment_vocabulary import ITEM_ROLE
from app.utils.prompts import load_prompt

DRESSED = "dressed"
PADDING_GRAY = (128, 128, 128)
GLASSES_ON_FACE = (
    "Draw the glasses on the face exactly as in their photo, the frame sitting "
    "naturally on the nose, without changing the face behind them."
)


@dataclass(frozen=True)
class DressedOutfit:
    """What both steps need to know. `garments` are snapshot records, in image order."""

    garments: list[dict]
    items: dict[str, ClothingItem]
    measurements: dict[str, object] | None
    style_notes: str | None
    note: str | None
    wishes: list[str]
    tucked: bool
    pose: str
    has_face: bool


def data_block(name: str, value: object) -> str:
    """One block of data for a prompt. Its text cannot open or close a block."""
    data = json.dumps(value).replace("<", "\\u003c").replace(">", "\\u003e")
    return f"\n<{name}>\n{data}\n</{name}>"


def is_layer(garment: dict) -> bool:
    return ITEM_ROLE.get(garment["type"]) in {"mid_layer", "outer_layer"} or garment["layer"] in {
        "mid",
        "outer",
    }


def padded_photo(path: str) -> bytes:
    """The whole photo on a plain gray 2:3 canvas, neither stretched nor cropped."""
    service = ImageService()
    photo = ImageOps.exif_transpose(
        service._open_bounded(service.get_image_path(path).read_bytes(), Path(path).suffix)
    ).convert("RGB")
    width = max(photo.width, round(photo.height * 2 / 3))
    height = max(photo.height, round(photo.width * 3 / 2))
    canvas = Image.new("RGB", (width, height), PADDING_GRAY)
    canvas.paste(photo, ((width - photo.width) // 2, (height - photo.height) // 2))
    return service.encode_variant(canvas, ImageVariant("", "", 1600, 85))


def fill(template: str, **parts: str) -> str:
    """Fill the fixed text in, and drop the lines that stay empty."""
    text = load_prompt(template)
    for name, part in parts.items():
        text = text.replace(f"{{{name}}}", part)
    return "\n".join(line for line in text.splitlines() if line)


def garment_record(garment: dict, items: dict[str, ClothingItem]) -> dict:
    fields = ("type", "colors", "primary_color", "layer", "fit", "size")
    record = {field: garment[field] for field in fields if field in garment}
    item = items.get(garment["id"])
    if item is not None and is_layer(garment):
        material = (item.tags or {}).get("material")
        record |= {"material": material} if material else {}
        record |= {"notes": item.notes} if item.notes else {}
    return record


def clothes_prompt(outfit: DressedOutfit) -> str:
    types = {(garment["type"] or "").strip().lower() for garment in outfit.garments}
    accessories = [
        "A watch goes on the person's left wrist." if "watch" in types else "",
        GLASSES_ON_FACE
        if any(garment.get("always_in_preview") for garment in outfit.garments)
        else "",
        load_prompt("outfit_preview_underwear")
        if any(ITEM_ROLE.get(kind) == "underwear" for kind in types)
        else "",
    ]
    asked = outfit.wishes or outfit.note
    prompt = fill(
        "outfit_preview_dressed",
        person_images="second one" if outfit.has_face else "first one",
        face=load_prompt("outfit_preview_dressed_face") if outfit.has_face else "",
        leaner=", unless a standing wish or <change_request> asks for a leaner look"
        if asked
        else "",
        outer=load_prompt("outfit_preview_dressed_outer")
        if any(is_layer(garment) for garment in outfit.garments)
        else "",
        tuck="Tuck a top worn with pants into the pants; outer layers stay outside."
        if outfit.tucked
        else "Tops stay untucked, with the hem outside the pants.",
        accessories="\n".join(filter(None, accessories)),
        wishes=load_prompt("outfit_preview_dressed_wishes") if outfit.wishes else "",
        note=load_prompt("outfit_preview_dressed_note") if outfit.note else "",
    )
    records = [garment_record(garment, outfit.items) for garment in outfit.garments]
    blocks = {
        "present_slots": sorted({garment["type"] for garment in outfit.garments}),
        "garment_data": records,
        "body_measurements": outfit.measurements,
        "style_notes": outfit.style_notes,
        "preview_preferences": outfit.wishes,
        "change_request": outfit.note,
    }
    return prompt + "".join(data_block(name, value) for name, value in blocks.items() if value)


def stance_prompt(outfit: DressedOutfit) -> str:
    typed = ("outfit_preview_stance_note", "outfit_preview_typed_pose")
    prompt = fill(
        "outfit_preview_stance",
        pose=outfit.pose,
        tuck="a tucked top stays tucked" if outfit.tucked else "tops stay untucked",
        face=load_prompt("outfit_preview_dressed_face") if outfit.has_face else "",
        wishes=load_prompt("outfit_preview_stance_wishes") if outfit.wishes else "",
        note="\n".join(load_prompt(name) for name in typed) if outfit.note else "",
    )
    blocks = {"preview_preferences": outfit.wishes, "change_request": outfit.note}
    return prompt + "".join(data_block(name, value) for name, value in blocks.items() if value)


async def draw_dressed(
    send: Callable[[list[bytes], str], Awaitable[bytes]],
    shrink: Callable[[bytes], bytes],
    photo: bytes,
    face: bytes | None,
    garment_images: list[bytes],
    outfit: DressedOutfit,
) -> bytes:
    """Two paid calls. An error in either one ends the drawing."""
    close_up = [face] if face is not None else []
    clothed = await send([photo, *close_up, *garment_images], clothes_prompt(outfit))
    first = await asyncio.to_thread(shrink, clothed)
    return await send([first, *close_up], stance_prompt(outfit))
