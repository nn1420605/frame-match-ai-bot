from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageOps


@dataclass(frozen=True)
class Palette:
    colors: tuple[tuple[int, int, int], ...]
    average: tuple[int, int, int]
    luminance: float
    saturation: float


def _luminance(rgb: tuple[int, int, int]) -> float:
    r, g, b = (value / 255 for value in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def analyze_palette(image: Image.Image, color_count: int = 5) -> Palette:
    image = ImageOps.exif_transpose(image).convert("RGB")
    image.thumbnail((500, 500))
    quantized = image.quantize(colors=color_count, method=Image.Quantize.MEDIANCUT).convert("RGB")
    counted = sorted(quantized.getcolors(maxcolors=500 * 500) or [], reverse=True)
    colors = tuple(color for _, color in counted[:color_count])

    pixels = np.asarray(image, dtype=np.float32).reshape(-1, 3)
    average = tuple(int(value) for value in pixels.mean(axis=0))
    channel_max = pixels.max(axis=1)
    channel_min = pixels.min(axis=1)
    saturation = float(np.mean((channel_max - channel_min) / np.maximum(channel_max, 1)))
    return Palette(colors, average, _luminance(average), saturation)

