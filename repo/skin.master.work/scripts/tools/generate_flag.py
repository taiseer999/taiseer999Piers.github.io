#!/usr/bin/env python3
"""
Generate Kodi media-flag PNGs (4× supersampled rounded pills).

Creates three variant families:
  serif   – IBM Plex Serif Bold  (Default fontset)
  mono    – iMWriting Mono Nerd Font Bold (iMWriting / iMWritingPropo / iMWritingMono)
  inter   – Inter Bold

Each family produces:
  black/  – solid #000000 pill + white text + subtle glass rim
  tintable/ – transparent pill + white-diagonal-gradient overlay + white text + glass rim

The tintable gradient (flag_bg_diag.png) is generated once and composited so
<colordiffuse="focus"> can recolor it for a focused state.
"""

from __future__ import annotations

import importlib
import os
import sys

from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPT_DIR)
MEDIA_DIR = os.path.join(ROOT, "media", "flags")
FONTS_DIR = os.path.join(ROOT, "fonts")
OUT_BASE = os.path.join(MEDIA_DIR)

W, H = 240, 90  # 4× supersampled (60×22 × 4)
RADIUS = 20     # corner radius (px at 4×)
PAD = 12        # text padding inside pill
BORDER_ALPHA = 64   # semi-transparent glass rim
BORDER_COLOR = (255, 255, 255, BORDER_ALPHA)

# Gradient assets
GRAD_PATH = os.path.join(OUT_BASE, "flag_bg_diag.png")
SOLID_PATH = os.path.join(OUT_BASE, "flag_bg_solid.png")
GRAD_ALPHA = 120  # white gradient base alpha (top-left)

# Font paths (4× supersampled bold weights)
FONTS = {
    "serif": os.path.join(FONTS_DIR, "IBMPlexSerif-Bold.ttf"),
    "mono": os.path.join(FONTS_DIR, "iMWritingMonoNerdFontMono-Bold.ttf"),
    "inter": os.path.join(FONTS_DIR, "Inter-Bold.ttf"),
}

# Existing base flags (stem only – .png stripped)
EXISTING_STEMS = [
    # Audio codecs
    "AAC", "AC3", "ALAC", "AMR", "APE", "ATMOS", "ATRAC", "DD+", "DD",
    "DSD", "DTS-HDHR", "DTS-HDMA", "DTS-X", "DTS", "E-AC-3", "EAC3",
    "FLAC", "G711", "G722", "G726", "IAMF", "LPCM", "MP1", "MP2", "MP3",
    "MPEGH", "MLP", "MUSEPACK", "OPUS", "PCM", "QDESIGN", "REALAUDIO",
    "SHORTEN", "SPEEX", "TTA", "TRUEHD", "VORBIS", "WAVPACK",
    "WMA", "WMA1", "WMA2", "WMALOSSLESS", "WMAPRO",
    # Video codecs
    "AV1", "AVS2", "AVS3", "AVC", "BINK", "CINEFORM", "CINEPAK",
    "DIRAC", "DIVX", "DNXHD", "DNXHR", "EVC", "FFV1", "FLV1", "H261", "H263",
    "H264", "H266", "HEVC", "HLG", "HUFFYUV", "INDEO", "JPEG2000",
    "LCEVC", "LAGARITH", "MJPEG", "MPEG1", "MPEG2", "MPEG4",
    "PRORES", "RAWVIDEO", "SMACKER", "THEORA", "UTVIDEO", "VC1",
    "VOB", "VP6", "VP7", "VP8", "VP9", "VVC",
    "WMV", "WMV1", "WMV2", "WMV3", "XVID",
    # Resolutions & HDR
    "1080P", "1.0", "2.0", "4K", "5.1", "6.1", "7.1", "720P", "8K",
    "SD", "SDR", "DV", "DV2", "HDR10", "HDR10+",
    # Bit depth
    "8-BIT", "10-BIT", "12-BIT", "16-BIT",
    # Color space
    "BT.709", "REC.709", "BT.2020", "REC.2020", "BT.601",
    "SMPTE-C", "DCI-P3", "SRGB",
    # Fallback
    "unknown",
]

# Map stems to custom display text (filename stays as the stem key)
TEXT_OVERRIDES = {
    "unknown": "?",
}

# Resolution suffixes to add
RES_SUFFIXES = [
    "144p", "240p", "360p", "480p", "540p", "576p",
    "720p", "768p", "1080p", "1440p", "2160p", "4320p",
]

# ---------------------------------------------------------------------------
# Aspect-ratio constants (24 standard ratios)
# ---------------------------------------------------------------------------

# 960×360 canvas (4× supersampled)
ASPECT_W = 960
ASPECT_H = 360
BOX_H = 360        # height of the proportional box (90 at 1×)
BOX_R = 80         # corner radius at 4× (20 at 1×)
TEXT_START_FS = 112 # font size at 4× (28 at 1×)

# Aspect-ratio → (numerator, denominator) for rectangle rendering
ASPECT_RATIOS_NUM_DEN = [
    (1, 1), (4, 3), (11, 8), (10, 7), (32, 23), (64, 45),
    (3, 2), (25, 16), (8, 5), (9, 11), (5, 3), (7, 4),
    (16, 9), (89, 50), (79, 44), (9, 5), (37, 20), (47, 25),
    (2, 1), (11, 5), (47, 20), (239, 100), (6, 5), (191, 75),
]

# Aspect-ratio → decimal label for "dec_" filenames
ASPECT_LABELS = [
    "1.00", "1.33", "1.38", "1.43", "1.39", "1.42",
    "1.50", "1.56", "1.60", "0.82", "1.67", "1.75",
    "1.78", "1.78", "1.80", "1.80", "1.85", "1.88",
    "2.00", "2.20", "2.35", "2.39", "1.20", "2.55",
]

# Aspect-ratio → display string for the flag text
ASPECT_RATIOS = [
    "1:1", "1.33:1", "1.37:1", "1.43:1", "1.39:1", "1.42:1",
    "3:2", "25:16", "8:5", "9:11", "5:3", "7:4",
    "16:9", "89:50", "79:44", "9:5", "37:20", "47:25",
    "2:1", "11:5", "47:20", "2.39:1", "6:5", "191:75",
]

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _decimal_to_ratio_str(num: int, den: int) -> str:
    """Convert a num:den pair into a human-readable ratio string.

    Simple fractions get colon notation (4:3, 16:9), others keep decimal
    notation (2.35:1) for ratios that don't divide evenly.
    """
    # Known simple ratios → colon notation
    SIMPLE = {
        (1, 1): "1:1",
        (4, 3): "4:3",
        (3, 2): "3:2",
        (16, 9): "16:9",
        (2, 1): "2:1",
        (5, 3): "5:3",
        (7, 4): "7:4",
        (6, 5): "6:5",
        (9, 5): "9:5",
        (8, 5): "8:5",
        (25, 16): "25:16",
        (89, 50): "89:50",
        (79, 44): "79:44",
    }
    if (num, den) in SIMPLE:
        return SIMPLE[(num, den)]
    # For complex ratios, format as "X.XX:1"
    ratio = num / den
    if ratio < 2:
        # e.g. 0.82 → "0.82:1" but we want "11:9" or similar
        # For non-simple, fall back to decimal with :1
        return f"{ratio:.2f}:1"
    if den == 1:
        return f"{num}:1"
    if den > 1:
        # e.g. 47:20 → 2.35 → "2.35:1"
        return f"{ratio:.2f}:1"
    return f"{ratio:.2f}:1"


def _ensure_pillow():
    try:
        importlib.import_module("PIL")
    except ImportError:
        sys.exit("Pillow is required.  Install with:  pip install Pillow")


def _load_font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def _create_gradient() -> Image.Image:
    """Return a 240×90 RGBA image with a diagonal gradient (#FFFFFF → #666666)."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    px = img.load()
    for y in range(H):
        for x in range(W):
            t = (x / (W - 1)) * 0.65 + (y / (H - 1)) * 0.35  # 0 at TL → 1 at BR
            v = int(255 - t * 153)  # 255 (#FFF) → 102 (#66)
            px[x, y] = (v, v, v, 255)
    return img


def _save_gradient():
    """Save flag_bg_diag.png: diagonal gradient masked with a slight-inset pill."""
    grad = _create_gradient()
    pill_mask = _make_pill_mask(inset=1, radius=RADIUS - 1)
    masked = Image.composite(grad, Image.new("RGBA", (W, H), (0, 0, 0, 0)), pill_mask)
    masked.save(GRAD_PATH, "PNG")


def _create_solid_fill() -> Image.Image:
    """Return a 240×90 RGBA image filled with uniform pure white (no gradient)."""
    return Image.new("RGBA", (W, H), (255, 255, 255, 255))


def _save_solid_fill():
    """Save flag_bg_solid.png: uniform white pill masked with a slight-inset pill."""
    fill = _create_solid_fill()
    pill_mask = _make_pill_mask(inset=1, radius=RADIUS - 1)
    masked = Image.composite(fill, Image.new("RGBA", (W, H), (0, 0, 0, 0)), pill_mask)
    masked.save(SOLID_PATH, "PNG")


def _make_pill_mask(inset: int = 0, radius: int | None = None) -> Image.Image:
    """Return a 240×90 RGBA mask: white=inside pill, black=outside.

    * ``inset=0``  → full-edge pill (used for fill/overlay text boxes).
    * ``inset>0``  → slightly smaller pill so corners are fully transparent
                      (used for gradient assets).
    """
    if radius is None:
        radius = RADIUS
    rx = max(0, radius - inset)
    mask = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle(
        [inset, inset, W - 1 - inset, H - 1 - inset],
        radius=rx,
        fill=(255, 255, 255, 255),
    )
    return mask


def _make_pill_bg(style: str) -> Image.Image:
    """Return a 240×90 RGBA image with rounded pill + glass border."""
    # Rounded-pill base: fully transparent
    base = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(base)
    # Rounded rect (inset 1px so the 1px border sits exactly on the edge)
    r = RADIUS
    draw.rounded_rectangle(
        [1, 1, W - 2, H - 2],
        radius=r - 1,
        fill=(0, 0, 0, 0),
        outline=BORDER_COLOR,
    )

    if style == "black":
        # Solid black pill with rounded corners
        black = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        bdraw = ImageDraw.Draw(black)
        bdraw.rounded_rectangle(
            [0, 0, W - 1, H - 1],
            radius=r,
            fill=(0, 0, 0, 255),
        )
        base = Image.alpha_composite(black, base)

    elif style == "tintable":
        # Transparent interior – only glass rim border.
        # <colordiffuse> on the XML layer tints the background layer (flag_bg_diag.png).
        pass  # base is already transparent with border outline

    elif style == "fill":
        # Semi-transparent dark fill (aspect-fill variant)
        fill = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        bdraw = ImageDraw.Draw(fill)
        bdraw.rounded_rectangle(
            [0, 0, W - 1, H - 1],
            radius=r,
            fill=(0, 0, 0, 160),
        )
        base = Image.alpha_composite(fill, base)
        grad = _load_gradient()
        pill_mask = _make_pill_mask()
        grad_cropped = Image.composite(grad, Image.new("RGBA", (W, H), (0, 0, 0, 0)), pill_mask)
        base = Image.alpha_composite(grad_cropped, base)

    elif style == "overlay":
        # Mostly transparent pill – background shows through (aspect-overlay)
        overlay = Image.new("RGBA", (W, H), (0, 0, 0, 30))
        odraw = ImageDraw.Draw(overlay)
        odraw.rounded_rectangle(
            [0, 0, W - 1, H - 1],
            radius=r,
            fill=(0, 0, 0, 30),
        )
        base = Image.alpha_composite(overlay, base)

    return base


def _draw_centered_text(img: Image.Image, text: str, font: ImageFont.FreeTypeFont) -> None:
    """Draw white text centered in the pill, splitting on '|' into two lines."""
    draw = ImageDraw.Draw(img)
    font_path = font.path if hasattr(font, "path") else font
    lines = [l.strip() for l in text.split("|")]

    if len(lines) == 1:
        # ---- Single-line: anchor="mm" at (W/2, H/2), shrink until BOTH width and height fit ----
        label = lines[0]
        for fs in range(72, 16, -1):
            f = _load_font(font_path, fs)
            bx = draw.textbbox((0, 0), label, font=f)
            bw, bh = bx[2] - bx[0], bx[3] - bx[1]
            if bw <= W * 0.80 and bh <= H * 0.62:
                break
        draw.text((W / 2, H / 2), label, font=f, fill=(255, 255, 255, 255), anchor="mm")

    else:
        # ---- Two-line: true ink height, shrink until total height and max width fit ----
        line1, line2 = lines[0], lines[1]
        gap = 2  # small inter-line gap at 4×
        max_total_h = H * 0.72
        max_w = W * 0.82

        for fs in range(72, 16, -1):
            f1 = _load_font(font_path, fs)
            f2 = _load_font(font_path, fs)
            bx1 = draw.textbbox((0, 0), line1, font=f1)
            bx2 = draw.textbbox((0, 0), line2, font=f2)
            w1, h1 = bx1[2] - bx1[0], bx1[3] - bx1[1]
            w2, h2 = bx2[2] - bx2[0], bx2[3] - bx2[1]
            if max(w1, w2) <= max_w and (h1 + gap + h2) <= max_total_h:
                break

        # Midpoint of total block (h1 + gap + h2) at H/2 → per-line mm anchor positions
        cx = W / 2
        y1 = H / 2 - (h2 + gap) / 2
        y2 = H / 2 + (h1 + gap) / 2

        draw.text((cx, y1), line1, font=f1, fill=(255, 255, 255, 255), anchor="mm")
        draw.text((cx, y2), line2, font=f2, fill=(255, 255, 255, 255), anchor="mm")


def _generate_flag(
    stem: str,
    variant: str,
    font_name: str,
) -> str:
    """Generate one flag PNG.  Returns the output path."""
    out_dir = os.path.join(OUT_BASE, font_name, variant)
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{stem}.png")

    img = _make_pill_bg(variant)

    font_path = FONTS[font_name]
    font = _load_font(font_path, 40)
    display_text = TEXT_OVERRIDES.get(stem, stem)
    _draw_centered_text(img, display_text, font)
    img.save(out_path, "PNG")
    return out_path


def _load_gradient() -> Image.Image:
    """Load the diagonal-gradient overlay (generate if missing)."""
    _save_gradient()
    return Image.open(GRAD_PATH)


# ---------------------------------------------------------------------------
# Aspect-ratio flag generator
# ---------------------------------------------------------------------------


def _draw_aspect_rect(
    img: Image.Image,
    num: int,
    den: int,
    variant: str,
) -> None:
    """Draw a proportional rounded box on the 960×360 canvas.

    Variant controls the box fill:
      black  – solid black box + white glass rim
      fill   – gradient-filled box (no text, no rim)
      overlay – transparent interior + white glass rim
    """
    draw = ImageDraw.Draw(img)
    cx, cy = ASPECT_W / 2, ASPECT_H / 2  # (480, 180)

    # Proportional box: height=BOX_H, width scaled by ratio, capped at ASPECT_W-16
    ratio = num / den
    box_w = max(int(1.15 * BOX_H), min(int(BOX_H * ratio), ASPECT_W - 16))
    box_h = BOX_H

    x1 = cx - box_w / 2
    y1 = cy - box_h / 2
    x2 = cx + box_w / 2
    y2 = cy + box_h / 2

    if variant == "black":
        # Solid black box + glass rim
        draw.rounded_rectangle(
            [x1, y1, x2, y2],
            radius=BOX_R,
            fill=(0, 0, 0, 255),
        )
        draw.rounded_rectangle(
            [x1 + 2, y1 + 2, x2 - 2, y2 - 2],
            radius=BOX_R - 2,
            fill=None,
            outline=(255, 255, 255, 75),
            width=8,
        )
    elif variant == "fill":
        # Gradient-filled box: draw white box first, then clip gradient to it
        draw.rounded_rectangle(
            [x1, y1, x2, y2],
            radius=BOX_R,
            fill=(255, 255, 255, 255),
        )
    elif variant == "overlay":
        # Transparent interior + glass rim only
        draw.rounded_rectangle(
            [x1 + 2, y1 + 2, x2 - 2, y2 - 2],
            radius=BOX_R - 2,
            fill=None,
            outline=(255, 255, 255, 75),
            width=8,
        )


def _generate_aspect_flag(
    ratio_idx: int,
    variant: str,
    font_name: str,
) -> str:
    """Generate one aspect-ratio flag PNG.  Returns the output path."""
    label = ASPECT_LABELS[ratio_idx]   # decimal like "1.00", "2.39"
    num, den = ASPECT_RATIOS_NUM_DEN[ratio_idx]
    ratio_str = _decimal_to_ratio_str(num, den)

    out_dir = os.path.join(OUT_BASE, font_name, "aspect", variant)
    os.makedirs(out_dir, exist_ok=True)

    # ---- Proportional box geometry (shared) ----
    cx, cy = (ASPECT_W - 1) // 2, (ASPECT_H - 1) // 2  # (479, 179)
    ratio = num / den
    box_w = max(int(1.15 * BOX_H), min(int(BOX_H * ratio), ASPECT_W - 16))
    box_h = BOX_H
    x1 = (ASPECT_W - box_w) // 2
    y1 = (ASPECT_H - box_h) // 2
    x2 = x1 + box_w - 1
    y2 = y1 + box_h - 1

    if variant == "fill":
        # ---- Fill variant: gradient-filled box, no text, no rim ----
        # No white base; composite gradient directly onto transparent canvas.
        grad = _load_aspect_gradient(box_w, box_h)
        box_mask = Image.new("L", (ASPECT_W, ASPECT_H), 0)
        box_draw = ImageDraw.Draw(box_mask)
        box_draw.rounded_rectangle(
            [x1, y1, x2, y2],
            radius=BOX_R,
            fill=255,
        )
        img = Image.composite(grad, Image.new("RGBA", (ASPECT_W, ASPECT_H), (0, 0, 0, 0)), box_mask)
        fill_path = os.path.join(out_dir, f"{label}.png")
        img.save(fill_path, "PNG")

    elif variant == "black":
        # ---- Black variant: solid box + rim + text ----
        # dec_ copy: filename = decimal, text = decimal
        dec_img = _build_black_canvas(cx, cy, box_w, box_h, x1, y1, x2, y2)
        _draw_aspect_text(dec_img, label, font_name, box_w)
        dec_path = os.path.join(out_dir, f"dec_{label}.png")
        dec_img.save(dec_path, "PNG")

        # rat_ copy: filename = ratio, text = ratio
        rat_img = _build_black_canvas(cx, cy, box_w, box_h, x1, y1, x2, y2)
        _draw_aspect_text(rat_img, ratio_str, font_name, box_w)
        rat_path = os.path.join(out_dir, f"rat_{ratio_str.replace(':', '_')}.png")
        rat_img.save(rat_path, "PNG")

    elif variant == "overlay":
        # ---- Overlay variant: rim + transparent + text ----
        # dec_ copy: filename = decimal, text = decimal
        dec_img = _build_overlay_canvas(cx, cy, box_w, box_h, x1, y1, x2, y2)
        _draw_aspect_text(dec_img, label, font_name, box_w)
        dec_path = os.path.join(out_dir, f"dec_{label}.png")
        dec_img.save(dec_path, "PNG")

        # rat_ copy: filename = ratio (colons → underscores), text = ratio
        rat_img = _build_overlay_canvas(cx, cy, box_w, box_h, x1, y1, x2, y2)
        _draw_aspect_text(rat_img, ratio_str, font_name, box_w)
        rat_path = os.path.join(out_dir, f"rat_{ratio_str.replace(':', '_')}.png")
        rat_img.save(rat_path, "PNG")

    elif variant == "solid":
        # ---- Solid variant: solid white box + rim + text ----
        dec_img = _build_solid_canvas(cx, cy, box_w, box_h, x1, y1, x2, y2)
        _draw_aspect_text(dec_img, label, font_name, box_w)
        dec_path = os.path.join(out_dir, f"dec_{label}.png")
        dec_img.save(dec_path, "PNG")

        rat_img = _build_solid_canvas(cx, cy, box_w, box_h, x1, y1, x2, y2)
        _draw_aspect_text(rat_img, ratio_str, font_name, box_w)
        rat_path = os.path.join(out_dir, f"rat_{ratio_str.replace(':', '_')}.png")
        rat_img.save(rat_path, "PNG")

    elif variant == "tintable":
        # ---- Tintable variant: gradient-filled box + rim + text ----
        grad = _load_aspect_gradient(box_w, box_h)
        box_mask = Image.new("L", (ASPECT_W, ASPECT_H), 0)
        box_draw = ImageDraw.Draw(box_mask)
        box_draw.rounded_rectangle(
            [x1, y1, x2, y2],
            radius=BOX_R,
            fill=255,
        )
        grad_masked = Image.composite(grad, Image.new("RGBA", (ASPECT_W, ASPECT_H), (0, 0, 0, 0)), box_mask)

        # Rim border
        rim = Image.new("RGBA", (ASPECT_W, ASPECT_H), (0, 0, 0, 0))
        rim_draw = ImageDraw.Draw(rim)
        rim_draw.rounded_rectangle(
            [x1 + 2, y1 + 2, x2 - 2, y2 - 2],
            radius=BOX_R - 2,
            fill=None,
            outline=(255, 255, 255, 75),
            width=8,
        )

        dec_img = Image.alpha_composite(Image.new("RGBA", (ASPECT_W, ASPECT_H), (0, 0, 0, 0)), grad_masked)
        dec_img = Image.alpha_composite(dec_img, rim)
        _draw_aspect_text(dec_img, label, font_name, box_w)
        dec_path = os.path.join(out_dir, f"dec_{label}.png")
        dec_img.save(dec_path, "PNG")

        rat_img = Image.alpha_composite(Image.new("RGBA", (ASPECT_W, ASPECT_H), (0, 0, 0, 0)), grad_masked)
        rat_img = Image.alpha_composite(rat_img, rim)
        _draw_aspect_text(rat_img, ratio_str, font_name, box_w)
        rat_path = os.path.join(out_dir, f"rat_{ratio_str.replace(':', '_')}.png")
        rat_img.save(rat_path, "PNG")

    return out_dir


def _build_black_canvas(
    cx: float, cy: float,
    box_w: int, box_h: int,
    x1: float, y1: float, x2: float, y2: float,
) -> Image.Image:
    """Build a black-box + glass-rim canvas (no text)."""
    img = Image.new("RGBA", (ASPECT_W, ASPECT_H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        [x1, y1, x2, y2],
        radius=BOX_R,
        fill=(0, 0, 0, 255),
    )
    draw.rounded_rectangle(
        [x1 + 2, y1 + 2, x2 - 2, y2 - 2],
        radius=BOX_R - 2,
        fill=None,
        outline=(255, 255, 255, 75),
        width=8,
    )
    return img


def _build_overlay_canvas(
    cx: float, cy: float,
    box_w: int, box_h: int,
    x1: float, y1: float, x2: float, y2: float,
) -> Image.Image:
    """Build a rim-only (transparent interior) canvas (no text)."""
    img = Image.new("RGBA", (ASPECT_W, ASPECT_H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        [x1 + 2, y1 + 2, x2 - 2, y2 - 2],
        radius=BOX_R - 2,
        fill=None,
        outline=(255, 255, 255, 75),
        width=8,
    )
    return img


def _build_solid_canvas(
    cx: float, cy: float,
    box_w: int, box_h: int,
    x1: float, y1: float, x2: float, y2: float,
) -> Image.Image:
    """Build a solid white box + glass-rim canvas (no text)."""
    img = Image.new("RGBA", (ASPECT_W, ASPECT_H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        [x1, y1, x2, y2],
        radius=BOX_R,
        fill=(255, 255, 255, 255),
    )
    draw.rounded_rectangle(
        [x1 + 2, y1 + 2, x2 - 2, y2 - 2],
        radius=BOX_R - 2,
        fill=None,
        outline=(255, 255, 255, 75),
        width=8,
    )
    return img


def _draw_aspect_text(
    img: Image.Image,
    text: str,
    font_name: str,
    box_w: int,
) -> None:
    """Draw scaled white text on the aspect canvas, centered at (480,180).

    Starts at font_size=112, shrinks until bbox fits within 78% of box_w
    and 48% of box_h, using anchor="mm".
    """
    draw = ImageDraw.Draw(img)
    font_path = FONTS[font_name]
    fs = TEXT_START_FS  # 112 at 4×

    max_text_w = box_w * 0.78
    max_text_h = BOX_H * 0.48

    for _ in range(80):  # safety limit
        f = _load_font(font_path, fs)
        bbox = draw.textbbox((0, 0), text, font=f)
        bw = bbox[2] - bbox[0]
        bh = bbox[3] - bbox[1]
        if bw <= max_text_w and bh <= max_text_h:
            break
        fs -= 1

    draw.text((ASPECT_W / 2, ASPECT_H / 2), text, font=f,
              fill=(255, 255, 255, 255), anchor="mm")


def _load_aspect_gradient(box_w: int, box_h: int) -> Image.Image:
    """Generate a fresh diagonal-gradient at ``(box_w, box_h)`` and centre
    it on a full ``(ASPECT_W, ASPECT_H)`` canvas.

    Gradient: ``t = (x / max(1, box_w-1)) * 0.65 + (y / max(1, box_h-1)) * 0.35``,
    ``v = int(255 - t * 153)``, RGBA ``(v, v, v, 255)``.

    Returns a 960×360 RGBA image with the gradient centred so it can be
    composited directly onto the transparent canvas.
    """
    grad = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
    px = grad.load()
    for y in range(box_h):
        for x in range(box_w):
            t = (x / max(1, box_w - 1)) * 0.65 + (y / max(1, box_h - 1)) * 0.35
            v = int(255 - t * 153)
            px[x, y] = (v, v, v, 255)

    full = Image.new("RGBA", (ASPECT_W, ASPECT_H), (0, 0, 0, 0))
    off_x = int((ASPECT_W - box_w) / 2)
    off_y = int((ASPECT_H - box_h) / 2)
    full.paste(grad, (off_x, off_y))
    return full


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main():
    _ensure_pillow()
    _save_gradient()
    _save_solid_fill()

    stems = sorted(set(EXISTING_STEMS + RES_SUFFIXES))
    families = list(FONTS.keys())
    variants = ["black", "tintable"]

    total = len(stems) * len(families) * len(variants)
    count = 0

    for font_name in families:
        for variant in variants:
            for stem in stems:
                _generate_flag(stem, variant, font_name)
                count += 1
                if count % 10 == 0:
                    print(f"\r  [{count}/{total}] {font_name}/{variant}/{stem}", end="", flush=True)

    # Aspect-ratio flags
    aspect_variants = ["black", "fill", "overlay", "solid", "tintable"]
    for font_name in families:
        for variant in aspect_variants:
            for i in range(len(ASPECT_RATIOS)):
                _generate_aspect_flag(i, variant, font_name)
                count += 1

    print(f"\nDone — generated {count} flag PNGs (including aspect ratios).")


if __name__ == "__main__":
    main()
