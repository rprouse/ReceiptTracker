import io
from PIL import Image, ImageOps

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except Exception:  # pragma: no cover - HEIC support is best-effort
    pass


def process_image(data: bytes, max_edge: int = 2000, quality: int = 85) -> bytes:
    """Return an EXIF-oriented, metadata-stripped, downscaled JPEG."""
    with Image.open(io.BytesIO(data)) as img:
        img = ImageOps.exif_transpose(img)  # bake orientation into pixels
        img = img.convert("RGB")            # drop alpha/mode quirks, strips EXIF on save
        longest = max(img.size)
        if longest > max_edge:
            scale = max_edge / longest
            new_size = (round(img.width * scale), round(img.height * scale))
            img = img.resize(new_size, Image.LANCZOS)
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=quality)
        return out.getvalue()
