"""Draw the extension icons: three bars, the character 三 and three subtitle lines.

Usage:  python tools/make_icons.py
Requires (dev-only):  pip install pillow
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

OUT_DIR = Path(__file__).resolve().parent.parent / "extension" / "icons"
SIZES = (16, 32, 48, 128)
BACKGROUND = (21, 23, 26, 255)
INK = (236, 235, 230, 255)
CAPTION = (242, 201, 76, 255)


def draw(size: int) -> Image.Image:
    scale = 4  # supersample, then downscale for clean edges
    s = size * scale
    image = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw_ctx = ImageDraw.Draw(image)
    radius = round(s * 0.22)
    draw_ctx.rounded_rectangle((0, 0, s - 1, s - 1), radius=radius, fill=BACKGROUND)

    bar_h = round(s * 0.105)
    gap = round(s * 0.085)
    total = 3 * bar_h + 2 * gap
    top = (s - total) // 2
    left = round(s * 0.2)
    widths = (round(s * 0.6), round(s * 0.6), round(s * 0.42))
    for index, width in enumerate(widths):
        y = top + index * (bar_h + gap)
        draw_ctx.rounded_rectangle(
            (left, y, left + width, y + bar_h),
            radius=max(1, bar_h // 3),
            fill=CAPTION if index == 2 else INK,
        )
    return image.resize((size, size), Image.LANCZOS)


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for size in SIZES:
        path = OUT_DIR / f"icon{size}.png"
        draw(size).save(path)
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
