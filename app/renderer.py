from __future__ import annotations

import random
from io import BytesIO

from PIL import Image, ImageDraw, ImageEnhance, ImageOps

from app.models import Frame


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[index : index + 2], 16) for index in (0, 2, 4))


def render_preview(artwork: Image.Image, frame: Frame, canvas_size: int = 1000) -> bytes:
    artwork = ImageOps.exif_transpose(artwork).convert("RGB")
    artwork.thumbnail((760, 760), Image.Resampling.LANCZOS)
    frame_px = max(42, min(115, frame.width_mm * 3))
    inner_shadow = 12
    width = artwork.width + 2 * (frame_px + inner_shadow)
    height = artwork.height + 2 * (frame_px + inner_shadow)
    base = Image.new("RGB", (width, height), _hex_to_rgb(frame.color_hex))
    draw = ImageDraw.Draw(base, "RGBA")
    rng = random.Random(frame.id)

    if frame.material.casefold() == "дерево" or "дерев" in frame.color_name.casefold():
        for _ in range(max(width, height) // 3):
            offset = rng.randrange(0, max(width, height))
            shade = rng.randrange(12, 35)
            draw.line((0, offset, width, offset), fill=(70, 40, 18, shade), width=2)
    else:
        for offset in range(0, frame_px, 7):
            alpha = max(8, 45 - offset // 2)
            draw.rectangle((offset, offset, width - offset, height - offset), outline=(255, 255, 255, alpha))

    x = frame_px + inner_shadow
    y = frame_px + inner_shadow
    draw.rectangle((frame_px, frame_px, width - frame_px, height - frame_px), fill=(15, 15, 15, 120))
    base.paste(artwork, (x, y))
    base = ImageEnhance.Contrast(base).enhance(1.03)

    background = Image.new("RGB", (canvas_size, canvas_size), (238, 236, 232))
    base.thumbnail((canvas_size - 100, canvas_size - 100), Image.Resampling.LANCZOS)
    background.paste(base, ((canvas_size - base.width) // 2, (canvas_size - base.height) // 2))
    output = BytesIO()
    background.save(output, format="JPEG", quality=92, optimize=True)
    return output.getvalue()

