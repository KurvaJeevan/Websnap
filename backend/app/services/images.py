
import io
import warnings
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps

from app.core.config import settings

# Register additional Pillow format handlers.
try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass

try:
    import pillow_avif
except ImportError:
    pass

MAX_PIXELS = 120_000_000
Image.MAX_IMAGE_PIXELS = MAX_PIXELS

EDGES = {"thumb": 400, "preview": 1600}

SUPPORTED_FORMATS = {
    "JPEG": (".jpg", "image/jpeg"),
    # iPhones and cameras save Portrait/Ultra HDR/Multi-Picture JPEGs as MPO (JPEG container with extra frames/metadata).
    "MPO": (".jpg", "image/jpeg"),
    "PNG": (".png", "image/png"),
    "WEBP": (".webp", "image/webp"),
    "HEIC": (".heic", "image/heic"),
    "HEIF": (".heif", "image/heif"),
    "AVIF": (".avif", "image/avif"),
}

def inspect_image(path, decode_pixels: bool = True) -> tuple[int, int]:
    """Validate image content, format and dimensions.

    Pass decode_pixels=False inside HTTP upload requests to avoid decoding huge
    24-40 MP images into RAM on low-memory instances (the worker decodes fully).
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)

            with Image.open(path) as im:
                if im.format not in SUPPORTED_FORMATS:
                    raise ValueError(
                        f"Unsupported image format: {im.format or 'unknown'}."
                    )

                w, h = im.size

                if w <= 0 or h <= 0 or w * h > MAX_PIXELS:
                    raise ValueError("Image dimensions are too large or invalid.")

                im.verify()

            if decode_pixels:
                # Reopen and fully decode the image (used by worker/small-asset endpoints).
                with Image.open(path) as im:
                    im.load()

            return w, h

    except ValueError:
        raise
    except Exception as e:
        raise ValueError(
            "Invalid, corrupted or unsupported image. "
            "Please upload a valid JPG, PNG, WebP, HEIC, HEIF or AVIF image."
        ) from e


def extract_taken_at(src) -> datetime | None:
    """Read EXIF DateTimeOriginal (fallback: DateTime) for accurate event-time sorting and filtering."""
    try:
        with Image.open(src) as im:
            exif = im.getexif()
            raw = None
            try:
                exif_ifd = exif.get_ifd(0x8769)
                raw = exif_ifd.get(36867) or exif_ifd.get(36868)
            except Exception:
                pass
            if not raw:
                raw = exif.get(306)
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8", "ignore")
            if isinstance(raw, str):
                raw = raw.strip().split(".")[0]
                return datetime.strptime(raw, "%Y:%m:%d %H:%M:%S")
    except Exception:
        return None
    return None


def get_image_format(src):
    with Image.open(src) as im:
        fmt = im.format
        if fmt not in SUPPORTED_FORMATS:
            raise ValueError("Unsupported image format.")
        return fmt


def get_extension(src):
    return SUPPORTED_FORMATS[get_image_format(src)][0]


def get_mime_type(src):
    return SUPPORTED_FORMATS[get_image_format(src)][1]


def render_jpeg(src, edge: int, quality: int = 84) -> bytes:
    """Create browser-compatible JPEG previews with low peak memory usage."""
    with Image.open(src) as im:
        try:
            im.draft("RGB", (edge, edge))
        except Exception:
            pass
        im = ImageOps.exif_transpose(im)

        # Preserve transparency against a white background.
        if im.mode in ("RGBA", "LA") or "transparency" in im.info:
            rgba = im.convert("RGBA")
            background = Image.new("RGB", rgba.size, (255, 255, 255))
            background.paste(rgba, mask=rgba.getchannel("A"))
            im = background
        elif im.mode != "RGB":
            im = im.convert("RGB")

        im.thumbnail((edge, edge), Image.Resampling.LANCZOS)

        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality, optimize=True)
        return buf.getvalue()


def staging_path(wedding_id: str, photo_id: str) -> Path:
    return Path(settings.staging_dir) / wedding_id / f"{photo_id}.jpg"


def derivative_path(wedding_id: str, photo_id: str, kind: str) -> Path:
    return Path(settings.cache_dir) / wedding_id / f"{photo_id}_{kind}.jpg"


def write_derivatives_pair(wedding_id: str, photo_id: str, src, quality: int = 84) -> tuple[bytes, bytes]:
    """Generate and return (thumb_bytes, preview_bytes) in a single low-RAM decode pass."""
    out: dict[str, bytes] = {}
    max_edge = max(EDGES.values())
    with Image.open(src) as im:
        try:
            im.draft("RGB", (max_edge, max_edge))
        except Exception:
            pass
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA") or "transparency" in im.info:
            rgba = im.convert("RGBA")
            background = Image.new("RGB", rgba.size, (255, 255, 255))
            background.paste(rgba, mask=rgba.getchannel("A"))
            rgb = background
        elif im.mode != "RGB":
            rgb = im.convert("RGB")
        else:
            rgb = im

        # Largest edge first so the thumbnail reuses the already-decoded preview image.
        for kind, edge in sorted(EDGES.items(), key=lambda kv: -kv[1]):
            rgb.thumbnail((edge, edge), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            rgb.save(buf, "JPEG", quality=quality, optimize=True)
            data = buf.getvalue()
            p = derivative_path(wedding_id, photo_id, kind)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            out[kind] = data

    return out["thumb"], out["preview"]


def write_derivatives(wedding_id: str, photo_id: str, src) -> bytes:
    """Generate preview and thumbnail in a single decode pass; returns thumb JPEG bytes."""
    thumb, _ = write_derivatives_pair(wedding_id, photo_id, src)
    return thumb
