"""Download and deduplicate the public baguette-frame catalogue.

The shop creates a separate product for every size and glass option.  The bot
needs one representative product for each baguette article, so this script
keeps the available no-glass product with the smallest price.
"""

from __future__ import annotations

import argparse
import html
import json
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from html.parser import HTMLParser
from http.client import IncompleteRead
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

COLLECTION_URL = "https://vsepodramniki.ru/collection/rama-bagetnaya"
COLLECTION_JSON_URL = f"{COLLECTION_URL}.json"
PAGE_SIZE = 100
ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data" / "frames.json"
OFFERS_OUTPUT = ROOT / "data" / "offers.json"
USER_AGENT = "FrameMatchAI/1.0 (portfolio catalogue importer)"


COLOR_HEX = {
    "бежевый": "#C7AD8B",
    "белый": "#F0EEE8",
    "бирюзовый": "#4D9B95",
    "бронза": "#8C673E",
    "голубой": "#6F9EAF",
    "желтый": "#D7A62A",
    "зелёный": "#496C4C",
    "зеленый": "#496C4C",
    "золотистый": "#B28A3B",
    "золото": "#B28A3B",
    "коричневый": "#6F4A2E",
    "красный": "#9B2D2F",
    "серебристый": "#A7A9AC",
    "серебро": "#A7A9AC",
    "серый": "#707276",
    "синий": "#244D72",
    "черный": "#171717",
    "чёрный": "#171717",
}


class ProductParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.products: list[dict] = []

    def handle_starttag(self, _tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        raw = values.get("data-product-json")
        if not raw:
            return
        try:
            self.products.append(json.loads(html.unescape(raw)))
        except json.JSONDecodeError:
            return


@dataclass
class CatalogItem:
    id: str
    name: str
    color_name: str
    color_hex: str
    material: str
    profile: str
    width_mm: int
    height_mm: int
    size: str
    sku: str
    price_rub: int
    available: bool
    image_url: str
    source_url: str


@dataclass
class CatalogOffer:
    frame_id: str
    width_cm: float
    height_cm: float
    size: str
    sku: str
    price_rub: int
    source_url: str
    image_url: str
    available: bool


def fetch(url: str, attempts: int = 4) -> str:
    for attempt in range(attempts):
        try:
            request = Request(url, headers={"User-Agent": USER_AGENT})
            with urlopen(request, timeout=30) as response:
                return response.read().decode("utf-8", errors="replace")
        except (HTTPError, URLError, TimeoutError, IncompleteRead):
            if attempt == attempts - 1:
                raise
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError("unreachable")


def page_url(page: int) -> str:
    return f"{COLLECTION_JSON_URL}?{urlencode({'page': page, 'page_size': PAGE_SIZE})}"


def load_page(page: int, cache_dir: Path) -> dict:
    cache_file = cache_dir / f"page-{page:04d}.json"
    if cache_file.exists():
        try:
            return json.loads(cache_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            cache_file.unlink()
    data = json.loads(fetch(page_url(page)))
    cache_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def parse_products(page_html: str) -> list[dict]:
    parser = ProductParser()
    parser.feed(page_html)
    return parser.products


def property_map(product: dict) -> dict[str, str]:
    property_names = {
        prop["id"]: prop["title"] for prop in product.get("properties", [])
    }
    return {
        property_names.get(item.get("property_id"), ""): item.get("title", "")
        for item in product.get("characteristics", [])
    }


def number(value: str) -> int:
    match = re.search(r"\d+", value or "")
    return int(match.group()) if match else 0


def approximate_color(color: str) -> str:
    normalized = color.lower().replace("ё", "е")
    for name, value in COLOR_HEX.items():
        if name.replace("ё", "е") in normalized:
            return value
    return "#8A8178"


def image_url(product: dict) -> str:
    images = product.get("images") or []
    if not images:
        return ""
    image = images[0]
    return (
        image.get("large_url")
        or image.get("original_url")
        or image.get("url")
        or ""
    )


def convert(product: dict) -> CatalogItem | None:
    props = property_map(product)
    article = props.get("Артикул багета", "").strip()
    variants = product.get("variants") or []
    variant = next(
        (item for item in variants if "без стекла" in item.get("title", "").lower()),
        variants[0] if variants else None,
    )
    if not article or not variant or "без стекла" not in variant.get("title", "").lower():
        return None

    color = props.get("Цвет", "не указан")
    permalink = product.get("permalink", "")
    return CatalogItem(
        id=article,
        name=f"{color.capitalize()} {props.get('Серия багета', article)}",
        color_name=color,
        color_hex=approximate_color(color),
        material=props.get("Материал", "не указан"),
        profile=props.get("Профиль багета", "классический"),
        width_mm=number(props.get("Ширина профиля", "")),
        height_mm=number(props.get("Высота профиля", "")),
        size=props.get("Размер окна", variant.get("title", "").split("/")[0].strip()),
        sku=variant.get("sku", ""),
        price_rub=round(float(variant.get("price") or 0)),
        available=bool(variant.get("available", False)),
        image_url=image_url(product),
        source_url=f"https://vsepodramniki.ru/product/{permalink}",
    )


def choose(current: CatalogItem | None, candidate: CatalogItem) -> CatalogItem:
    if current is None:
        return candidate
    if candidate.available and not current.available:
        return candidate
    if candidate.available == current.available and candidate.price_rub < current.price_rub:
        return candidate
    return current


def dimensions(value: str) -> tuple[float, float] | None:
    match = re.search(r"(\d+(?:[.,]\d+)?)\s*[xх×]\s*(\d+(?:[.,]\d+)?)", value)
    if not match:
        return None
    return tuple(float(item.replace(",", ".")) for item in match.groups())


def to_offer(item: CatalogItem) -> CatalogOffer | None:
    parsed = dimensions(item.size)
    if parsed is None:
        return None
    return CatalogOffer(
        frame_id=item.id,
        width_cm=parsed[0],
        height_cm=parsed[1],
        size=item.size,
        sku=item.sku,
        price_rub=item.price_rub,
        source_url=item.source_url,
        image_url=item.image_url,
        available=item.available,
    )


def choose_offer(current: CatalogOffer | None, candidate: CatalogOffer) -> CatalogOffer:
    if current is None or (candidate.available and not current.available):
        return candidate
    if candidate.available == current.available:
        if not current.image_url and candidate.image_url:
            return candidate
        if candidate.price_rub < current.price_rub:
            return candidate
    return current


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--max-pages", type=int, default=0)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--offers-output", type=Path, default=OFFERS_OUTPUT)
    parser.add_argument("--cache-dir", type=Path, default=ROOT / "work" / "catalog-pages")
    args = parser.parse_args()

    args.cache_dir.mkdir(parents=True, exist_ok=True)
    first_data = load_page(1, args.cache_dir)
    total_products = int(first_data["count"])
    total_pages = math.ceil(total_products / PAGE_SIZE)
    if args.max_pages:
        total_pages = min(total_pages, args.max_pages)

    pages: dict[int, list[dict]] = {1: first_data["products"]}
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as executor:
        futures = {
            executor.submit(load_page, page, args.cache_dir): page
            for page in range(2, total_pages + 1)
        }
        for index, future in enumerate(as_completed(futures), start=1):
            page = futures[future]
            pages[page] = future.result()["products"]
            if index % 25 == 0:
                print(f"Downloaded pages: {index + 1}/{total_pages}", flush=True)

    unique: dict[str, CatalogItem] = {}
    offers: dict[tuple[str, float, float], CatalogOffer] = {}
    parsed_products = 0
    for page in sorted(pages):
        products = pages[page]
        parsed_products += len(products)
        for product in products:
            item = convert(product)
            if item:
                unique[item.id] = choose(unique.get(item.id), item)
                offer = to_offer(item)
                if offer:
                    normalized = tuple(sorted((offer.width_cm, offer.height_cm)))
                    key = (offer.frame_id, *normalized)
                    offers[key] = choose_offer(offers.get(key), offer)

    items = sorted(unique.values(), key=lambda item: (item.color_name, item.id))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps([asdict(item) for item in items], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    offer_items = sorted(
        offers.values(), key=lambda offer: (offer.width_cm, offer.height_cm, offer.frame_id)
    )
    args.offers_output.parent.mkdir(parents=True, exist_ok=True)
    args.offers_output.write_text(
        json.dumps([asdict(offer) for offer in offer_items], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(
        f"Done: {parsed_products} products, {len(items)} frames, "
        f"{len(offer_items)} size offers -> {args.output}",
        flush=True,
    )


if __name__ == "__main__":
    main()
