# -*- coding: utf-8 -*-
"""Generate poster-focus-ring PNG assets for 9-slice border="28".

Produces three textures in media/icons/:
  poster_focus_ring.png       – full ring (top+bottom+left+right)
  poster_focus_ring_top.png   – top slice (repeated vertically, 1px high)
  poster_focus_ring_bot.png   – bottom slice (repeated vertically, 1px high)

Each ring is a 28 px thick border drawn on a transparent background.
The border is a linear gradient from masterwork.tint.a to masterwork.tint.b
(so the skin's dynamic tint colours are applied at runtime via colordiffuse
on the tinted texture, but here we generate a neutral gradient base that
the skin's gradient-variable system drives).

For the gradient-ring mode the skin uses the two tint colours directly in
the XML <gradient> tag, so this script generates a subtle neutral gradient
as a fallback.  For the accent mode the ring is drawn in the accent colour.

Usage (on a desktop with Pillow):
    python3 generate_poster_ring.py [gradient|accent] [width]
  gradient  = default ring mode (two-tone gradient)
  accent    = single accent colour ring
  width     = ring width in px (default 28)
"""
import sys
from pathlib import Path

try:
    from PIL import Image, ImageDraw
except ImportError:
    print("ERROR: Pillow is required. Install it: pip install Pillow")
    sys.exit(1)

# --- Configuration ---
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "media" / "icons"
RING_WIDTH = 28          # 9-slice border parameter
SIZE = 64                # generate a 64 px tile that repeats

ACCENT_COLOR = (100, 181, 246, 255)    # accent blue
GRADIENT_TOP = (160, 120, 255, 255)   # gradient top tint (purple-ish)
GRADIENT_BOT = (255, 120, 180, 255)   # gradient bottom tint (pink-ish)


def make_ring(mode: str, width: int, size: int) -> Image.Image:
    """Return an RGBA Image of a ring (border) on transparent background."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Draw the border ring
    for y in range(size):
        for x in range(size):
            on_border = (
                x < width                      # left strip
                or x >= size - width           # right strip
                or y < width                   # top strip
                or y >= size - width           # bottom strip
            )
            if not on_border:
                continue

            if mode == "gradient":
                # Vertical gradient from GRADIENT_TOP to GRADIENT_BOT
                t = y / max(size - 1, 1)
                r = int(GRADIENT_TOP[0] * (1 - t) + GRADIENT_BOT[0] * t)
                g = int(GRADIENT_TOP[1] * (1 - t) + GRADIENT_BOT[1] * t)
                b = int(GRADIENT_TOP[2] * (1 - t) + GRADIENT_BOT[2] * t)
                a = int(GRADIENT_TOP[3] * (1 - t) + GRADIENT_BOT[3] * t)
                draw.point((x, y), fill=(r, g, b, a))
            else:
                # Accent mode – solid colour
                draw.point((x, y), fill=ACCENT_COLOR)

    return img


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "gradient"
    width = int(sys.argv[2]) if len(sys.argv) > 2 else RING_WIDTH

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    img = make_ring(mode, width, SIZE)

    base = OUTPUT_DIR / "poster_focus_ring.png"
    top  = OUTPUT_DIR / "poster_focus_ring_top.png"
    bot  = OUTPUT_DIR / "poster_focus_ring_bot.png"

    img.save(str(base))
    # Top slice: top `width` rows
    img.crop((0, 0, SIZE, width)).save(str(top))
    # Bottom slice: bottom `width` rows
    img.crop((0, SIZE - width, SIZE, SIZE)).save(str(bot))

    print(f"Generated {mode} poster ring assets in {OUTPUT_DIR}:")
    print(f"  {base.name}  ({SIZE}x{SIZE})")
    print(f"  {top.name}   ({SIZE}x{width})")
    print(f"  {bot.name}   ({SIZE}x{width})")


if __name__ == "__main__":
    main()
