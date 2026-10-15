"""Extract raster brand artwork. Run with: uv run --no-project --with pillow --with pymupdf python docs/brand/extract_brand.py"""

from io import BytesIO
from pathlib import Path

import pymupdf
from PIL import Image


ROOT = Path(__file__).resolve().parent
NAVY = (3, 18, 28)
PALETTE = {
    "night": "#03121c",
    "sweep": "#0d5075",
    "range": "#2a9fc0",
    "radar": "#45d2e7",
    "pulse": "#a6e7f7",
    "alert": "#e86f5c",
    "text": "#e6eef4",
    "muted": "#a9bfd0",
    "surface": "#0b1a27",
}


def crop(document, page, box, background):
    """Coordinates refer to the supplied 2133 × 1200 page previews."""
    resource = document[page - 1].get_images()[0][0]
    image = Image.open(BytesIO(document.extract_image(resource)["image"])).convert("RGB")
    sx, sy = image.width / 2133, image.height / 1200
    image = image.crop(tuple(round(v * (sx if i % 2 == 0 else sy)) for i, v in enumerate(box)))
    # PDF is JPEG-backed: remove near-background compression noise, retain edge coverage.
    pixels = []
    backgrounds = (background, NAVY) if background == (11, 26, 39) else (background,)
    for pixel in image.get_flattened_data():
        distance = min(max(abs(a - b) for a, b in zip(pixel, color)) for color in backgrounds)
        alpha = min(255, max(0, round((distance - 12) * 255 / 28)))
        pixels.append((*pixel, alpha))
    result = Image.new("RGBA", image.size)
    result.putdata(pixels)
    bounds = result.getbbox()
    assert bounds, f"Empty crop on page {page}"
    result = result.crop(bounds)
    padding = max(2, round(max(result.size) * 0.02))
    padded = Image.new("RGBA", (result.width + padding * 2, result.height + padding * 2))
    padded.alpha_composite(result, (padding, padding))
    return padded


def square(image, size, background=None):
    result = Image.new("RGBA", (size, size), (*background, 255) if background else (0, 0, 0, 0))
    content = image.copy()
    content.thumbnail((round(size * 0.8), round(size * 0.8)), Image.Resampling.LANCZOS)
    result.alpha_composite(content, ((size - content.width) // 2, (size - content.height) // 2))
    return result


def main():
    document = pymupdf.open(ROOT / "brand.pdf")
    assert len(document) == 14
    surface = (11, 26, 39)
    exports = {
        "seharadar-symbol": crop(document, 2, (1400, 460, 1965, 1010), surface),
        "seharadar-icon": crop(document, 4, (215, 297, 460, 537), surface),
        "seharadar-logo-horizontal-dark": crop(document, 4, (1585, 350, 2000, 485), surface),
        "seharadar-logo-horizontal-light": crop(document, 4, (1585, 795, 2005, 945), (243, 246, 249)),
        "seharadar-logo-stacked-dark": crop(document, 4, (1140, 282, 1480, 555), surface),
        "seharadar-symbol-monochrome": crop(document, 4, (215, 750, 460, 985), surface),
    }
    for name, image in exports.items():
        image.save(ROOT / f"{name}.png", optimize=True)
    for size in (16, 32, 48):
        square(exports["seharadar-icon"], size, NAVY).convert("RGB").save(ROOT / f"seharadar-favicon-{size}.png")
    square(exports["seharadar-symbol"], 180, NAVY).convert("RGB").save(ROOT / "seharadar-apple-touch-icon.png")
    square(exports["seharadar-symbol"], 512, NAVY).save(ROOT / "seharadar-badge.png")
    placeholder = Image.new("RGBA", (1200, 675), (*NAVY, 255))
    mark = square(exports["seharadar-symbol"], 360)
    placeholder.alpha_composite(mark, (420, 157))
    placeholder.convert("RGB").save(ROOT / "seharadar-placeholder.png", optimize=True)
    (ROOT / "palette.css").write_text(
        "/* Brand PDF, page 6. Canonical swatches, not a complete UI theme. */\n:root {\n"
        + "".join(f"  --seharadar-{name}: {value};\n" for name, value in PALETTE.items())
        + "}\n"
    )
    for path in ROOT.glob("seharadar-*.png"):
        with Image.open(path) as image:
            image.verify()
    print("Extracted 12 PNG assets and palette.css from brand.pdf.")


if __name__ == "__main__":
    main()
