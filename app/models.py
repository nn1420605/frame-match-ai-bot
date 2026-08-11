from dataclasses import dataclass


@dataclass(frozen=True)
class Frame:
    id: str
    name: str
    color_name: str
    color_hex: str
    material: str
    profile: str
    width_mm: int
    source_url: str
    height_mm: int = 0
    size: str = ""
    sku: str = ""
    price_rub: int = 0
    image_url: str = ""
    available: bool = True


@dataclass(frozen=True)
class FrameOffer:
    frame_id: str
    width_cm: float
    height_cm: float
    size: str
    sku: str
    price_rub: int
    source_url: str
    image_url: str = ""
    available: bool = True


@dataclass(frozen=True)
class Recommendation:
    frame: Frame
    score: float
    reason: str


@dataclass(frozen=True)
class ArtInsight:
    style: str
    mood: str
    temperature: str
    summary: str
