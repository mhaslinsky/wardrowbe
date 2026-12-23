import os
import shutil
import uuid
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from pathlib import Path

import imagehash
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

from app.config import get_settings
from app.services import background_removal
from app.services.mask_cleanup import clean_cutout

settings = get_settings()


@dataclass(frozen=True)
class ImageVariant:
    path_field: str
    suffix: str
    max_px: int
    quality: int

    @property
    def box(self) -> tuple[int, int]:
        return (self.max_px, self.max_px)


# Thumbnails are 400px so that ~200px cards stay sharp on retina screens.
VARIANTS = (
    ImageVariant("image_path", "", 2400, 95),
    ImageVariant("medium_path", "_medium", 800, 90),
    ImageVariant("thumbnail_path", "_thumb", 400, 88),
)
ORIGINAL = VARIANTS[0]

# The app draws a picture stored under one of these as see-through.
SEE_THROUGH_SUFFIXES = (".png", ".webp")

# A split crop gets this much room around its box (of its longer side) so a box that clips a
# sleeve or a shoe still includes it.
SPLIT_CROP_PADDING = 0.02

IMAGE_MIME_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".heic": "image/heic",
    ".heif": "image/heif",
}
ALLOWED_EXTENSIONS = frozenset(IMAGE_MIME_TYPES)
ALLOWED_MIME_TYPES = frozenset(IMAGE_MIME_TYPES.values())


def backup_path_for(image_path: str) -> str:
    return f"{image_path.rsplit('.', 1)[0]}_orig.jpg"


def owned_backup(item) -> str | None:
    """The recorded original, if it is of the photo on show. Older rows can still record
    the original of a photo that has since left."""
    recorded = item.original_image_path
    if item.image_path and recorded == backup_path_for(item.image_path):
        return recorded
    return None


def _flatten_to_rgb(image: Image.Image) -> Image.Image:
    if image.mode in ("RGBA", "P", "LA"):
        background = Image.new("RGB", image.size, (255, 255, 255))
        if image.mode == "P":
            image = image.convert("RGBA")
        background.paste(image, mask=image.split()[-1] if image.mode == "RGBA" else None)
        return background
    if image.mode != "RGB":
        return image.convert("RGB")
    return image


def _replace_atomically(target: Path, write) -> None:
    """Write through a temporary file next to target, then swap it in: an interrupted or
    failed write never leaves a truncated backup that a later restore would trust."""
    tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        write(tmp)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


class ImageTooLargeError(ValueError):
    def __init__(self, pixels: int, limit_pixels: int):
        self.pixels = pixels
        self.limit_pixels = limit_pixels
        super().__init__(
            f"Image is {pixels / 1_000_000:.1f}MP, above the {limit_pixels / 1_000_000:.1f}MP limit"
        )


class ImageService:
    def __init__(self, storage_path: str | None = None):
        self.storage_path = Path(storage_path or settings.storage_path)
        self.storage_path.mkdir(parents=True, exist_ok=True)

    def _get_user_path(self, user_id: uuid.UUID) -> Path:
        user_path = self.storage_path / str(user_id)
        user_path.mkdir(parents=True, exist_ok=True)
        return user_path

    def _generate_filename(self, extension: str = ".jpg") -> str:
        """Generate a unique filename."""
        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        unique_id = uuid.uuid4().hex[:8]
        return f"{timestamp}_{unique_id}{extension}"

    def _convert_heic(self, image_data: bytes) -> Image.Image:
        """Convert HEIC/HEIF to PIL Image."""
        register_heif_opener()
        return Image.open(BytesIO(image_data))

    def _open_bounded(self, image_data: bytes, ext: str) -> Image.Image:
        """Open an upload without ever allocating a full-resolution buffer for it.

        Image.open parses only the header, and draft() picks a JPEG DCT scaling
        factor, so both run before any pixel decode. draft never scales below the
        requested box, so the variants generated afterwards are unaffected. It is
        a no-op for formats that cannot scale during decode, which is why the
        ceiling is checked on the post-draft size.
        """
        if ext in (".heic", ".heif"):
            image = self._convert_heic(image_data)
        else:
            image = Image.open(BytesIO(image_data))

        image.draft("RGB", ORIGINAL.box)

        pixels = image.size[0] * image.size[1]
        limit_pixels = int(settings.max_image_megapixels * 1_000_000)
        if pixels > limit_pixels:
            raise ImageTooLargeError(pixels, limit_pixels)

        return image

    def encode_variant(self, image: Image.Image, variant: ImageVariant) -> bytes:
        image = _flatten_to_rgb(image.copy())
        image.thumbnail(variant.box, Image.Resampling.LANCZOS)
        output = BytesIO()
        image.save(output, format="JPEG", quality=variant.quality, optimize=True)
        return output.getvalue()

    async def process_and_store(
        self,
        user_id: uuid.UUID,
        image_data: bytes,
        original_filename: str,
    ) -> dict[str, str]:
        """
        Process an uploaded image and store all sizes.

        Returns the relative path of each variant plus the pHash:
        {
            "image_path": "user_id/20240116_123456_abc123.jpg",
            "medium_path": "user_id/20240116_123456_abc123_medium.jpg",
            "thumbnail_path": "user_id/20240116_123456_abc123_thumb.jpg",
            "image_hash": "c3d4...",
        }
        """
        # Validate file extension
        ext = Path(original_filename).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise ValueError(f"Unsupported file type: {ext}")

        image = self._open_bounded(image_data, ext)

        # iPhones (and some Android cameras) store a raw sensor image plus an EXIF
        # orientation tag instead of rotating pixels, so portrait photos must be
        # transposed here or they end up sideways in storage and in AI tagging.
        image = ImageOps.exif_transpose(image)

        base_name = self._generate_filename(".jpg").rsplit(".", 1)[0]
        user_path = self._get_user_path(user_id)
        paths = {}

        for variant in VARIANTS:
            filename = f"{base_name}{variant.suffix}.jpg"
            (user_path / filename).write_bytes(self.encode_variant(image, variant))
            paths[variant.path_field] = f"{user_id}/{filename}"

        paths["image_hash"] = self._phash_of(image)
        return paths

    def crop_to_jpeg(
        self, image_path: str, left: float, top: float, width: float, height: float
    ) -> bytes:
        """Cut a box (fractions 0-1 of the stored photo) out of it as full-quality JPEG bytes.

        Stored photos are already upright, so a box drawn on one lines up with the pixels.
        """
        source = self.storage_path / image_path
        if not source.exists():
            raise ValueError(f"Image not found: {image_path}")
        with Image.open(source) as opened:
            image = _flatten_to_rgb(opened)
            full_w, full_h = image.size
            x0, y0 = left * full_w, top * full_h
            x1, y1 = x0 + width * full_w, y0 + height * full_h
            pad = SPLIT_CROP_PADDING * max(x1 - x0, y1 - y0)
            box = (
                max(int(x0 - pad), 0),
                max(int(y0 - pad), 0),
                min(int(x1 + pad) + 1, full_w),
                min(int(y1 + pad) + 1, full_h),
            )
            if box[2] - box[0] < 1 or box[3] - box[1] < 1:
                raise ValueError("The box is outside the photo")
            output = BytesIO()
            image.crop(box).save(output, format="JPEG", quality=VARIANTS[0].quality, optimize=True)
            return output.getvalue()

    def get_image_path(self, relative_path: str) -> Path:
        """Get full path for an image."""
        return self.storage_path / relative_path

    def delete_images(self, paths: dict[str, str | None]) -> None:
        """Delete all image files for an item."""
        for path in paths.values():
            if path:
                full_path = self.storage_path / path
                if full_path.exists():
                    full_path.unlink()

    def validate_image(self, image_data: bytes, content_type: str) -> bool:
        """Validate image data and content type."""
        # Check content type
        if content_type not in ALLOWED_MIME_TYPES:
            return False

        # Check file size (max 20MB)
        if len(image_data) > 20 * 1024 * 1024:
            return False

        # Try to open as image
        try:
            if content_type in ("image/heic", "image/heif"):
                self._convert_heic(image_data)
            else:
                Image.open(BytesIO(image_data))
            return True
        except Exception:
            return False

    def compute_phash(self, image_data: bytes, original_filename: str) -> str:
        """
        Compute perceptual hash (pHash) for an image.

        Returns a 16-character hex string representing the 64-bit hash.
        """
        image = self._open_bounded(image_data, Path(original_filename).suffix.lower())
        return self._phash_of(ImageOps.exif_transpose(image))

    def _phash_of(self, image: Image.Image) -> str:
        if image.mode != "RGB":
            image = image.convert("RGB")
        return str(imagehash.phash(image))

    def compute_phash_from_path(self, image_path: Path) -> str:
        """Compute pHash from a file path."""
        image = Image.open(image_path)
        if image.mode != "RGB":
            image = image.convert("RGB")
        phash = imagehash.phash(image)
        return str(phash)

    @staticmethod
    def hash_distance(hash1: str, hash2: str) -> int:
        """
        Compute Hamming distance between two hashes.

        Lower distance = more similar images.
        Distance 0 = identical/near-identical images.
        Distance < 10 = very similar images.
        """
        h1 = imagehash.hex_to_hash(hash1)
        h2 = imagehash.hex_to_hash(hash2)
        return h1 - h2

    @staticmethod
    def is_duplicate(hash1: str, hash2: str, threshold: int = 8) -> bool:
        """
        Check if two images are duplicates based on hash distance.

        Default threshold of 8 catches near-identical images while allowing
        for minor differences in lighting/compression.
        """
        return ImageService.hash_distance(hash1, hash2) <= threshold

    def _save_all_sizes(
        self,
        image: Image.Image,
        image_path: str,
        variant_paths: dict[str, str | None] | None = None,
    ) -> dict[str, str]:
        base_path = image_path.rsplit(".", 1)[0]
        paths = {}
        staged = []
        try:
            # Finish every write before replacing any stored variant.
            for variant in VARIANTS:
                if variant is ORIGINAL:
                    path = image_path
                elif variant_paths is not None:
                    path = variant_paths.get(variant.path_field)
                    if not path:
                        continue
                else:
                    extension = ".webp" if image_path.endswith(".png") else ".jpg"
                    path = f"{base_path}{variant.suffix}{extension}"
                target = self.storage_path / path
                temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
                staged.append((temporary, target))
                extension = Path(path).suffix.lower()
                if extension == ".png":
                    resized = image.copy()
                    resized.thumbnail(variant.box, Image.Resampling.LANCZOS)
                    resized.save(temporary, "PNG")
                elif extension == ".webp":
                    temporary.write_bytes(self.encode_cutout_variant(image, variant))
                else:
                    temporary.write_bytes(self.encode_variant(image, variant))
                paths[variant.path_field] = path
            for temporary, target in staged:
                os.replace(temporary, target)
        finally:
            for temporary, _target in staged:
                temporary.unlink(missing_ok=True)
        return paths

    def _store_new(self, image: Image.Image, directory: str, extension: str) -> dict[str, str]:
        relative = f"{directory}/{self._generate_filename(extension)}"
        try:
            return self._save_all_sizes(image, relative)
        except BaseException:
            base = relative.rsplit(".", 1)[0]
            preview = ".webp" if extension == ".png" else extension
            self.delete_images(
                {
                    variant.path_field: f"{base}{variant.suffix}{extension if variant is ORIGINAL else preview}"
                    for variant in VARIANTS
                }
            )
            raise

    def _save_as(
        self,
        image: Image.Image,
        image_path: str,
        variant_paths: dict[str, str | None] | None,
        *,
        see_through: bool,
    ) -> dict[str, str]:
        """Overwrite in place only when the name still says what the picture is: the app
        reads .png and .webp as see-through."""
        suffix = Path(image_path).suffix.lower()
        if suffix == ".png" if see_through else suffix not in SEE_THROUGH_SUFFIXES:
            return self._save_all_sizes(image, image_path, variant_paths)
        extension = ".png" if see_through else ".jpg"
        return self._store_new(image, Path(image_path).parent.as_posix(), extension)

    def remove_background(
        self,
        image_path: str,
        bg_color: tuple[int, int, int] | None = None,
        variant_paths: dict[str, str | None] | None = None,
    ) -> dict[str, str]:
        original_full = self.storage_path / image_path

        if not original_full.exists():
            raise ValueError(f"Image not found: {image_path}")

        # A second removal starts again from the true original, so redoing a bad
        # cut-out does not cut a cut-out.
        beside = self.storage_path / backup_path_for(image_path)
        source_full = beside if beside.exists() else original_full

        image = Image.open(source_full).convert("RGB")
        provider = background_removal.get_provider()
        # Bound local model buffers; remote providers receive the full image.
        working = image.copy()
        if isinstance(provider, background_removal.RembgProvider):
            working.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        result = clean_cutout(working, provider.remove(working))
        if working.size != image.size:
            alpha = result.getchannel("A").resize(image.size, Image.Resampling.LANCZOS)
            result = image.convert("RGBA")
            result.putalpha(alpha)

        paths = None
        if bg_color is None:
            paths = self.store_cutout(result, Path(image_path).parent.as_posix())
        else:
            # Composite onto solid color background
            background = Image.new("RGBA", result.size, (*bg_color, 255))
            background.paste(result, mask=result.split()[3])
            final = background.convert("RGB")
            if Path(image_path).suffix.lower() in SEE_THROUGH_SUFFIXES:
                paths = self._store_new(final, Path(image_path).parent.as_posix(), ".jpg")

        # The backup sits beside the photo it belongs to. An existing one is never
        # overwritten: a second removal must keep the true original.
        stored_as = paths["image_path"] if paths else image_path
        backup = backup_path_for(stored_as)
        backup_full = self.storage_path / backup
        try:
            if not backup_full.exists():
                _replace_atomically(backup_full, lambda tmp: shutil.copy2(source_full, tmp))
            if paths is None:
                paths = self._save_all_sizes(final, image_path, variant_paths)
        except BaseException:
            if stored_as != image_path:
                self.delete_images({**paths, "backup": backup})
            raise

        paths["original_backup_path"] = backup
        return paths

    def restore_original(
        self, image_path: str, backup_path: str, variant_paths: dict[str, str | None] | None = None
    ) -> dict[str, str]:
        backup_full = self.storage_path / backup_path
        if not backup_full.exists():
            raise ValueError(f"Backup not found: {backup_path}")

        image = Image.open(backup_full)
        see_through = image.format == "PNG"
        if not see_through:
            image = image.convert("RGB")
        return self._save_as(image, image_path, variant_paths, see_through=see_through)

    def rotate_image(
        self,
        image_path: str,
        direction: str = "cw",
        variant_paths: dict[str, str | None] | None = None,
    ) -> dict[str, str]:
        """
        Rotate an image and regenerate all sizes.

        Args:
            image_path: Relative path to the original image (e.g., "user_id/filename.jpg")
            direction: "cw" for clockwise 90°, "ccw" for counter-clockwise 90°

        Returns:
            dict with updated paths (same as input since we overwrite)
        """
        original_full = self.storage_path / image_path

        if not original_full.exists():
            raise ValueError(f"Image not found: {image_path}")

        angle = -90 if direction == "cw" else 90  # PIL rotates counter-clockwise by default

        image = Image.open(original_full)
        if not image_path.endswith(".png"):
            image = _flatten_to_rgb(image)

        rotated = image.rotate(angle, expand=True)

        # The background-removal backup turns with the photo, so undoing or redoing
        # the removal later keeps the rotation. It is written only once the photo and its
        # sizes are saved: a failure there leaves both in the old orientation.
        backup_full = self.storage_path / backup_path_for(image_path)
        backup = None
        if backup_full.exists():
            backup = Image.open(backup_full)
            if backup.format != "PNG":
                backup = _flatten_to_rgb(backup)
            backup = backup.rotate(angle, expand=True)

        paths = self._save_all_sizes(rotated, image_path, variant_paths)
        if backup is not None:
            _replace_atomically(
                backup_full,
                lambda tmp: backup.save(
                    tmp, "PNG" if backup.mode == "RGBA" else "JPEG", quality=95
                ),
            )
        return paths

    def copy_photo(self, paths: dict[str, str]) -> dict[str, str]:
        """Copy all photo variants using a shared new basename."""
        copied = {}
        try:
            source_path = Path(paths["image_path"])
            filename = self._generate_filename(source_path.suffix)
            base = str(source_path.parent / Path(filename).stem)
            for variant in VARIANTS:
                if source := paths.get(variant.path_field):
                    target = f"{base}{variant.suffix}{Path(source).suffix}"
                    shutil.copy2(self.get_image_path(source), self.get_image_path(target))
                    copied[variant.path_field] = target
            return copied
        except BaseException:
            self.delete_images(copied)
            raise

    def encode_cutout_variant(self, image: Image.Image, variant: ImageVariant) -> bytes:
        resized = image.convert("RGBA")
        resized.thumbnail(variant.box, Image.Resampling.LANCZOS)
        output = BytesIO()
        resized.save(output, "WEBP", quality=80, method=6)
        return output.getvalue()

    def store_cutout(self, image: Image.Image, user_id: uuid.UUID) -> dict[str, str]:
        """Store a PNG original and WebP previews, removing partial writes on failure."""
        return self._store_new(image, str(user_id), ".png")
