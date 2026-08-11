from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from app.models import Frame, FrameOffer

CATALOG_PATH = Path(__file__).parent.parent / "data" / "frames.json"
OFFERS_PATH = Path(__file__).parent.parent / "data" / "offers.json"


def load_catalog(path: Path = CATALOG_PATH) -> list[Frame]:
    with path.open(encoding="utf-8") as file:
        rows = json.load(file)
    return [Frame(**row) for row in rows]


def load_offers(path: Path = OFFERS_PATH) -> list[FrameOffer]:
    with path.open(encoding="utf-8") as file:
        rows = json.load(file)
    return [FrameOffer(**row) for row in rows]


def load_catalog_for_size(width_cm: float, height_cm: float) -> list[Frame]:
    requested = tuple(sorted((round(width_cm, 1), round(height_cm, 1))))
    frames = {frame.id: frame for frame in load_catalog()}
    matches: list[Frame] = []
    for offer in load_offers():
        offered = tuple(sorted((round(offer.width_cm, 1), round(offer.height_cm, 1))))
        base = frames.get(offer.frame_id)
        if offered != requested or base is None or not offer.available:
            continue
        matches.append(
            replace(
                base,
                size=offer.size,
                sku=offer.sku,
                price_rub=offer.price_rub,
                source_url=offer.source_url,
                image_url=offer.image_url or base.image_url,
                available=offer.available,
            )
        )
    return matches
