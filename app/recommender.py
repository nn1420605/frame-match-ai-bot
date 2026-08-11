from __future__ import annotations

import colorsys
import math

from app.color_analysis import Palette
from app.models import Frame, Recommendation


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[index : index + 2], 16) for index in (0, 2, 4))


def _distance(first: tuple[int, int, int], second: tuple[int, int, int]) -> float:
    return math.sqrt(sum((a - b) ** 2 for a, b in zip(first, second, strict=True))) / 441.67


def _frame_kind(frame: Frame) -> str:
    rgb = _hex_to_rgb(frame.color_hex)
    saturation = colorsys.rgb_to_hsv(*(value / 255 for value in rgb))[1]
    luminance = sum(rgb) / (3 * 255)
    if saturation < 0.14:
        return "dark-neutral" if luminance < 0.45 else "light-neutral"
    if frame.material.casefold() == "дерево" or "дерев" in frame.color_name.casefold():
        return "wood"
    return "accent"


def _reason(frame: Frame, palette: Palette) -> str:
    kind = _frame_kind(frame)
    if kind == "dark-neutral":
        return "Тёмный нейтральный контур усиливает композицию и собирает насыщенные цвета."
    if kind == "light-neutral":
        return "Светлая рама оставляет работе больше воздуха и не спорит с её палитрой."
    if kind == "wood":
        return "Тёплый древесный оттенок поддерживает естественные и спокойные цвета картины."
    if palette.saturation > 0.35:
        return "Цветной акцент перекликается с насыщенной палитрой и делает оформление выразительным."
    return "Акцентный багет добавляет контраст сдержанной палитре картины."


def _style_bonus(frame: Frame, style: str) -> float:
    kind = _frame_kind(frame)
    if style == "minimal":
        return 0.18 if frame.width_mm <= 19 and kind in {"dark-neutral", "light-neutral"} else 0.0
    if style == "classic":
        return 0.18 if frame.profile == "классический" and kind in {"wood", "light-neutral"} else 0.0
    if style == "accent":
        return 0.18 if kind == "accent" or frame.width_mm >= 28 else 0.0
    return 0.0


def recommend_frames(
    palette: Palette,
    frames: list[Frame],
    limit: int = 3,
    style: str = "auto",
) -> list[Recommendation]:
    scored: list[tuple[float, Frame]] = []
    for frame in frames:
        frame_rgb = _hex_to_rgb(frame.color_hex)
        nearest = min(_distance(frame_rgb, color) for color in palette.colors)
        contrast = abs(sum(frame_rgb) / (3 * 255) - palette.luminance)
        neutrality = 1 - colorsys.rgb_to_hsv(*(value / 255 for value in frame_rgb))[1]
        score = 0.42 * nearest + 0.38 * contrast + 0.20 * neutrality + _style_bonus(frame, style)
        scored.append((score, frame))

    scored.sort(key=lambda item: item[0], reverse=True)
    selected: list[tuple[float, Frame]] = []
    used_kinds: set[str] = set()
    for item in scored:
        kind = _frame_kind(item[1])
        if kind not in used_kinds or len(scored) - len(selected) <= limit:
            selected.append(item)
            used_kinds.add(kind)
        if len(selected) == limit:
            break
    return [Recommendation(frame, score, _reason(frame, palette)) for score, frame in selected]
