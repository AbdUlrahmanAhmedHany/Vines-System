"""Draws the app icons (the Vines asterisk on lime) into app/static/icons. Run: python tools/make_icons.py"""
import math
from pathlib import Path

from PIL import Image, ImageDraw

LIME = (186, 255, 53, 255)
FOREST = (16, 35, 28, 255)
OUT = Path(__file__).resolve().parents[1] / "app" / "static" / "icons"


def asterisk(size, scale, background, rounded):
    """Six-spoke asterisk, centred, drawn 4x larger then reduced for smooth edges."""
    big = size * 4
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    if background:
        if rounded:
            draw.rounded_rectangle((0, 0, big - 1, big - 1), radius=int(big * 0.22), fill=LIME)
        else:
            draw.rectangle((0, 0, big, big), fill=LIME)
    cx = cy = big / 2
    radius = big * scale / 2
    width = max(2, int(big * scale * 0.17))
    for k in range(3):
        angle = math.radians(90 + k * 60)
        dx, dy = math.cos(angle) * radius, math.sin(angle) * radius
        draw.line((cx - dx, cy - dy, cx + dx, cy + dy), fill=FOREST, width=width)
    for k in range(6):  # round the spoke ends
        angle = math.radians(90 + k * 60)
        x, y = cx + math.cos(angle) * radius, cy + math.sin(angle) * radius
        draw.ellipse((x - width / 2, y - width / 2, x + width / 2, y + width / 2), fill=FOREST)
    return image.resize((size, size), Image.LANCZOS)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    # "any" icons: rounded tile. "maskable": full-bleed with the mark inside the central safe zone.
    for size in (192, 512):
        asterisk(size, 0.56, True, True).save(OUT / f"icon-{size}.png")
    asterisk(512, 0.40, True, False).save(OUT / "icon-maskable-512.png")
    # iOS rounds the corners itself, so it gets a full square.
    asterisk(180, 0.50, True, False).save(OUT / "apple-touch-icon.png")
    asterisk(32, 0.62, True, True).save(OUT / "favicon-32.png")


if __name__ == "__main__":
    main()
