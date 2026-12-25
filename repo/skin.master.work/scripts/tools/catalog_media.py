#!/usr/bin/env python3
"""
catalog_media.py — Fast asset profiler for Kodi skin media textures.

Walks deploy/skin.master.work/media/ (excluding flags/), inspects every
.png / .jpg / .webp file with PIL, cross-references XML usage, and writes
a structured Markdown report grouped by category.

Usage:
    python3 deploy/skin.master.work/scripts/catalog_media.py
"""

import os
import sys
import re
import colorsys
from pathlib import Path
from fractions import Fraction
from collections import defaultdict

# ── Paths ────────────────────────────────────────────────────────────────
BASE = Path(__file__).resolve().parent.parent  # …/deploy/skin.master.work
MEDIA = BASE / "media"
XML_DIR = BASE / "xml"
OUTPUT = BASE / "media_catalog.md"

SKIN_EXCLUDE = {"flags"}
EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}

# ── Helpers ──────────────────────────────────────────────────────────────

def aspect_ratio_str(w, h):
    """Return a reduced fraction string like '16:9' or '1.00:1'."""
    if w == 0 or h == 0:
        return "0:0"
    g = Fraction(w, h)
    if abs(g - round(g, 2)) < 1e-6:
        return f"{round(g, 2)}:1"
    num = round(g * 100)
    den = 100
    g2 = Fraction(num, den)
    return f"{g2.numerator}:{g2.denominator}"


def classify_alpha(img):
    """
    Classify the alpha profile of a (potentially RGBA) image.

    Returns one of:
      opaque            — no alpha channel or all α == 255
      hollow-frame      — center transparent but edges have opaque pixels
      shaped-silhouette — alpha varies, non-uniform, with both transparent
                          and opaque pixels (but not a simple frame)
      translucent-overlay — mostly transparent with soft alpha edges
    """
    if img.mode not in ("RGBA", "LA", "PA"):
        return "opaque"

    # Convert to RGBA for uniform handling
    if img.mode != "RGBA":
        img = img.convert("RGBA")

    alpha = img.getchannel("A")
    pixels = list(alpha.getdata())
    total = len(pixels)
    if total == 0:
        return "opaque"

    opaque_count = sum(1 for p in pixels if p == 255)
    transparent_count = sum(1 for p in pixels if p == 0)
    partial_count = total - opaque_count - transparent_count

    if transparent_count == 0 and partial_count == 0:
        return "opaque"

    w, h = img.size
    edge_pct = 0.05
    ew, eh = max(int(w * edge_pct), 1), max(int(h * edge_pct), 1)

    # Sample edges (border strip)
    edge_pixels = []
    for y in range(0, h, max(h // 20, 1)):
        for x in range(0, w, max(w // 20, 1)):
            if x < ew or x >= w - ew or y < eh or y >= h - eh:
                edge_pixels.append(alpha.getpixel((x, y)))
    edge_opaque = sum(1 for p in edge_pixels if p > 128)

    # Sample center (inner 60%)
    cx0, cy0 = int(w * 0.2), int(h * 0.2)
    cx1, cy1 = int(w * 0.8), int(h * 0.8)
    center_pixels = []
    step_x = max(1, (cx1 - cx0) // 10)
    step_y = max(1, (cy1 - cy0) // 10)
    for y in range(cy0, cy1, step_y):
        for x in range(cx0, cx1, step_x):
            center_pixels.append(alpha.getpixel((x, y)))
    center_transparent = sum(1 for p in center_pixels if p == 0)

    # Hollow frame: center mostly transparent but edges mostly opaque
    if center_transparent > len(center_pixels) * 0.7 and edge_opaque > len(edge_pixels) * 0.5:
        return "hollow-frame"

    # Translucent overlay: high partial alpha, not uniform
    if partial_count > total * 0.4 and transparent_count < total * 0.3:
        return "translucent-overlay"

    # Shaped silhouette: mix of transparent and opaque, but not a hollow frame
    if transparent_count > 0 and opaque_count > 0:
        return "shaped-silhouette"

    return "translucent-overlay"


def classify_tint(img):
    """
    Classify whether the image is tintable via <colordiffuse>.

    Returns:
      pure-white  — RGB >= 245 on all visible (non-zero-alpha) pixels
      grayscale   — R≈G≈B across all visible pixels
      pre-colored — has a dominant hue
    """
    if img.mode not in ("RGBA", "LA", "PA"):
        # JPEG / RGB images — check mode
        if img.mode != "RGBA":
            img = img.convert("RGBA")

    alpha = img.getchannel("A")
    pixels = list(img.getdata())

    # Sample up to 10000 pixels for performance
    step = max(1, len(pixels) // 10000)
    sampled = pixels[::step]

    rgb_values = []
    for r, g, b, a in sampled:
        if a > 30:  # skip near-transparent pixels
            rgb_values.append((r, g, b))

    if not rgb_values:
        return "pure-white"  # fallback: fully transparent = tintable

    # Check pure-white: all RGB >= 245
    all_white = all(r >= 245 and g >= 245 and b >= 245 for r, g, b in rgb_values)
    if all_white:
        return "pure-white"

    # Check grayscale: max(R,G,B) - min(R,G,B) <= 25 for all pixels
    gray_check = all(
        abs(max(r, g, b) - min(r, g, b)) <= 25
        for r, g, b in rgb_values
    )
    if gray_check:
        # Find average to report
        avg_r = sum(r for r, g, b in rgb_values) // len(rgb_values)
        avg_g = sum(g for r, g, b in rgb_values) // len(rgb_values)
        avg_b = sum(b for r, g, b in rgb_values) // len(rgb_values)
        return f"grayscale (≈#{avg_r:02x}{avg_g:02x}{avg_b:02x})"

    # Dominant color via histogram of sampled pixels
    hue_counts = defaultdict(int)
    for r, g, b in rgb_values:
        h, s, l = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
        # Bucket hues into 12 sectors
        sector = int(h * 12) % 12
        hue_counts[sector] += 1

    if hue_counts:
        dominant = max(hue_counts, key=hue_counts.get)
        hues = {
            0: "Red", 1: "Orange", 2: "Yellow", 3: "Yellow-Green",
            4: "Green", 5: "Cyan", 6: "Blue", 7: "Blue-Violet",
            8: "Violet", 9: "Magenta", 10: "Pink", 11: "Rose"
        }
        return f"pre-colored ({hues.get(dominant, 'Unknown')} dominant)"
    return "pre-colored (neutral)"


def xml_usage_count(filepath):
    """Count how many XML files reference this texture filename."""
    name = os.path.basename(filepath)
    name_no_ext = os.path.splitext(name)[0]
    count = 0
    total_refs = 0

    if not XML_DIR.exists():
        return 0, 0

    for xml_file in XML_DIR.rglob("*.xml"):
        try:
            text = xml_file.read_text(errors="replace")
        except Exception:
            continue

        # Match texture paths that contain this filename
        # Patterns: $VAR[...], texture://, addon.skinned(...), texture=..., $INFO[Skin.String(...)]
        # Also plain filenames in texture attributes
        refs = 0

        # Direct texture path references
        if name in text:
            refs += text.count(name)

        # Also check without extension for Kodi's implicit extension handling
        if name_no_ext in text and f"{name_no_ext}." not in text:
            refs += text.count(name_no_ext)

        total_refs += refs

        if total_refs > 0:
            count += 1

    return count, total_refs


def categorize(rel_path):
    """Guess a display category from the file path."""
    parts = [p.lower() for p in rel_path.parts]
    parent = parts[-2] if len(parts) > 1 else ""

    ring_keywords = {"ring", "outline", "border", "edge", "rings", "pst51", "s56_"}
    glow_keywords = {"glow", "shadow", "shaded", "shade", "vignette", "ambient"}
    mask_keywords = {"mask", "corner", "nib", "corner", "diffuse"}
    panel_keywords = {"panel", "pill", "bg", "back", "glass", "tint_glow"}
    icon_keywords = {"icon", "iconset", "default", "btn", "toggle", "spinner"}

    name = parts[-1].lower()
    if name in ("blank.png", "white.png"):
        return "Utility / Placeholders"

    if parent in SKIN_EXCLUDE or any(k in parent for k in SKIN_EXCLUDE):
        return "Flags / Region"

    if any(k in parent for k in ring_keywords) or any(k in name for k in ring_keywords):
        return "Rings & Outlines"
    if any(k in parent for k in glow_keywords) or any(k in name for k in glow_keywords):
        return "Glows & Shadows"
    if any(k in parent for k in mask_keywords) or any(k in name for k in mask_keywords):
        return "Masks & Corners"
    if any(k in parent for k in panel_keywords) or any(k in name for k in panel_keywords):
        return "Panels & Pills"
    if any(k in parent for k in icon_keywords) or any(k in name for k in icon_keywords):
        return "Icons"

    # Subdirectory-based
    if parent == "buttons":
        return "Icons"
    if parent == "ratings":
        return "Rings & Outlines"
    if parent in ("icons", "pinfo", "services", "season", "wn"):
        return "Icons"
    if parent == "svc":
        return "Icons"
    if parent in ("calibrate", "intro", "sounds"):
        return "Misc / Media"
    if parent in ("flaglogos", "ultrawide_flags"):
        return "Flags / Region"

    return "Uncategorized"


# ── Main ─────────────────────────────────────────────────────────────────

def main():
    print(f"[catalog_media] Scanning {MEDIA} …")

    entries = []
    skipped = 0
    errors = 0

    for root, dirs, files in os.walk(MEDIA):
        # Exclude flag directories at any depth
        rel = os.path.relpath(root, MEDIA)
        skip = False
        for seg in Path(rel).parts:
            if seg in SKIN_EXCLUDE:
                skip = True
                break
        if skip:
            continue

        for fname in files:
            ext = os.path.splitext(fname)[1].lower()
            if ext not in EXTENSIONS:
                continue

            fpath = Path(root) / fname
            rel = fpath.relative_to(MEDIA)

            try:
                with Image.open(fpath) as img:
                    w, h = img.size
                    ar = aspect_ratio_str(w, h)
                    alpha = classify_alpha(img)
                    tint = classify_tint(img)
            except Exception as exc:
                print(f"  [warn] {rel}: {exc}", file=sys.stderr)
                errors += 1
                continue

            xml_count, xml_refs = xml_usage_count(str(fpath))
            category = categorize(rel)

            entries.append({
                "rel": rel,
                "w": w,
                "h": h,
                "ar": ar,
                "alpha": alpha,
                "tint": tint,
                "xml_count": xml_count,
                "xml_refs": xml_refs,
                "category": category,
                "size_bytes": fpath.stat().st_size,
            })

            if len(entries) % 500 == 0:
                print(f"  … {len(entries)} files analysed …")

    print(f"[catalog_media] {len(entries)} images catalogued ({errors} errors).")

    # ── Group by category ──────────────────────────────────────────────
    cat_map = defaultdict(list)
    for e in entries:
        cat_map[e["category"]].append(e)

    # Sort within each category: used assets first, then by name
    for cat in cat_map:
        cat_map[cat].sort(key=lambda e: (-e["xml_count"], e["rel"].as_posix()))

    # ── Write Markdown report ─────────────────────────────────────────
    lines = []
    lines.append("# Media Asset Catalog — skin.darkliquidglass")
    lines.append("")
    lines.append(f"> Auto-generated by `scripts/catalog_media.py` on {Path(__file__).stem} — "
                 f"{len(entries)} textures across {len(cat_map)} categories.")
    lines.append("")
    lines.append("## Summary")
    lines.append("")

    total_used = sum(1 for e in entries if e["xml_count"] > 0)
    total_orphaned = sum(1 for e in entries if e["xml_count"] == 0)
    pure_white = sum(1 for e in entries if "pure-white" in e["tint"])
    hollow_frame = sum(1 for e in entries if e["alpha"] == "hollow-frame")

    lines.append(f"| Metric | Count |")
    lines.append(f"|--------|-------|")
    lines.append(f"| Total textures | **{len(entries)}** |")
    lines.append(f"| Actively used in XML | **{total_used}** |")
    lines.append(f"| Unused / Orphaned | **{total_orphaned}** |")
    lines.append(f"| Pure-white (colordiffuse-ready) | **{pure_white}** |")
    lines.append(f"| Hollow-frame (9-slice / border) | **{hollow_frame}** |")
    lines.append("")

    # ── Categories ─────────────────────────────────────────────────────
    ordered_cats = [
        "Rings & Outlines",
        "Glows & Shadows",
        "Masks & Corners",
        "Panels & Pills",
        "Icons",
        "Utility / Placeholders",
        "Flags / Region",
        "Misc / Media",
        "Uncategorized",
    ]

    for cat in ordered_cats:
        if cat not in cat_map:
            continue
        items = cat_map[cat]
        lines.append(f"## {cat}")
        lines.append("")
        lines.append(f"*{len(items)} asset{'s' if len(items) != 1 else ''}*")
        lines.append("")

        # Table header
        lines.append("| Texture | Dimensions | Aspect | Alpha | Tintable | XML refs |")
        lines.append("|---------|-----------|--------|-------|----------|----------|")

        for e in items:
            rel_str = f"`{e['rel']}`"
            size_str = f"{e['w']}×{e['h']}"
            ar_str = e['ar']
            alpha_str = e['alpha']
            # Highlight colordiffuse-ready
            tint_display = e['tint']
            if "pure-white" in tint_display:
                tint_display = f"**{tint_display}** ✓"
            elif "pre-colored" in tint_display:
                tint_display = f"*{tint_display}*"
            xml_str = f"{e['xml_count']} ({e['xml_refs']})" if e["xml_count"] > 0 else "❌ 0"
            lines.append(f"| {rel_str} | {size_str} | {ar_str} | {alpha_str} | {tint_display} | {xml_str} |")

        lines.append("")

    # ── Orphaned section (across all categories) ──────────────────────
    orphaned = [e for e in entries if e["xml_count"] == 0]
    if orphaned:
        lines.append("## Unused / Orphaned Assets")
        lines.append("")
        lines.append(f"*{len(orphaned)} texture{'s' if len(orphaned) != 1 else ''} with zero XML references — candidates for removal.*")
        lines.append("")
        lines.append("| Texture | Dimensions | Category |")
        lines.append("|---------|-----------|----------|")
        orphaned.sort(key=lambda e: (e["category"], e["rel"]))
        for e in orphaned:
            lines.append(f"| `{e['rel']}` | {e['w']}×{e['h']} | {e['category']} |")
        lines.append("")

    output_text = "\n".join(lines)
    OUTPUT.write_text(output_text, encoding="utf-8")
    print(f"[catalog_media] Report written → {OUTPUT}")
    print(f"[catalog_media] Done.")


# ── Entry ────────────────────────────────────────────────────────────────
from PIL import Image  # noqa: E402 (after main function for top-level import)
main()
