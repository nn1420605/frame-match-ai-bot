from PIL import Image

from app.catalog import load_catalog, load_catalog_for_size
from app.color_analysis import analyze_palette
from app.recommender import recommend_frames
from app.renderer import render_preview


def test_palette_extracts_image_characteristics():
    image = Image.new("RGB", (100, 100), (180, 40, 30))
    palette = analyze_palette(image)
    assert palette.average == (180, 40, 30)
    assert palette.saturation > 0.5
    assert palette.colors


def test_recommender_returns_three_unique_frames():
    palette = analyze_palette(Image.new("RGB", (100, 100), (80, 120, 160)))
    recommendations = recommend_frames(palette, load_catalog())
    assert len(recommendations) == 3
    assert len({item.frame.id for item in recommendations}) == 3


def test_catalog_contains_full_unique_assortment():
    catalog = load_catalog()
    assert len(catalog) >= 150
    assert len({frame.id for frame in catalog}) == len(catalog)
    assert all(frame.sku and frame.source_url and frame.price_rub > 0 for frame in catalog)


def test_catalog_matches_size_and_orientation():
    portrait = load_catalog_for_size(40, 50)
    landscape = load_catalog_for_size(50, 40)
    assert len(portrait) >= 150
    assert [(frame.id, frame.price_rub) for frame in portrait] == [
        (frame.id, frame.price_rub) for frame in landscape
    ]


def test_price_changes_with_product_size():
    large = {frame.id: frame.price_rub for frame in load_catalog_for_size(40, 50)}
    small = {frame.id: frame.price_rub for frame in load_catalog_for_size(30, 40)}
    shared = large.keys() & small.keys()
    assert shared
    assert any(large[frame_id] != small[frame_id] for frame_id in shared)


def test_style_changes_ranking():
    palette = analyze_palette(Image.new("RGB", (100, 100), (120, 120, 120)))
    catalog = load_catalog()
    minimal = recommend_frames(palette, catalog, style="minimal")
    accent = recommend_frames(palette, catalog, style="accent")
    assert [item.frame.id for item in minimal] != [item.frame.id for item in accent]


def test_alternative_batch_has_no_repeated_frames():
    palette = analyze_palette(Image.new("RGB", (100, 100), (90, 130, 170)))
    catalog = load_catalog_for_size(40, 50)
    first = recommend_frames(palette, catalog)
    shown = {item.frame.id for item in first}
    alternatives = recommend_frames(
        palette, [frame for frame in catalog if frame.id not in shown]
    )
    assert shown.isdisjoint(item.frame.id for item in alternatives)


def test_renderer_creates_jpeg_preview():
    artwork = Image.new("RGB", (300, 200), (40, 100, 180))
    frame = load_catalog()[0]
    result = render_preview(artwork, frame)
    assert result.startswith(b"\xff\xd8")
    assert len(result) > 1_000
