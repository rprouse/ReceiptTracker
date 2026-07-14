import io
from PIL import Image
from app.images import process_image


def _jpeg_bytes(w: int, h: int, orientation: int | None = None) -> bytes:
    img = Image.new("RGB", (w, h), (120, 180, 60))
    buf = io.BytesIO()
    if orientation is not None:
        exif = img.getexif()
        exif[0x0112] = orientation  # Orientation tag
        img.save(buf, format="JPEG", exif=exif)
    else:
        img.save(buf, format="JPEG")
    return buf.getvalue()


def test_downscales_longest_edge():
    out = process_image(_jpeg_bytes(3000, 1000), max_edge=2000)
    img = Image.open(io.BytesIO(out))
    assert max(img.size) == 2000
    assert img.format == "JPEG"


def test_small_image_not_upscaled():
    out = process_image(_jpeg_bytes(800, 600), max_edge=2000)
    img = Image.open(io.BytesIO(out))
    assert img.size == (800, 600)


def test_applies_exif_orientation_and_strips_it():
    # orientation 6 = rotate 90 CW on display -> a 100x200 becomes 200x100
    out = process_image(_jpeg_bytes(100, 200, orientation=6))
    img = Image.open(io.BytesIO(out))
    assert img.size == (200, 100)
    assert img.getexif().get(0x0112) is None
