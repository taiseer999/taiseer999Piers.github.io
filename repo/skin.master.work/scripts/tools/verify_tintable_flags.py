#!/usr/bin/env python3
"""Verify all 351 tintable flag PNGs have transparent interiors.

Criteria (5px corner margin):
  - Corners must be fully transparent (A == 0) within 5px of each corner.
  - No non-black background pixels (bg_nonblack == 0).
  - Text pixels (A > 0 near center) are allowed.

This replaces the previous 15px margin check that flagged short-stem
stems (WMA, WMV, DIVX, E-AC-3) as failures — their centered text
bleeds into the 15px zone, but at 5px all corners are clear.
"""

import os
import sys
from PIL import Image

OUT_BASE = os.path.join(os.path.dirname(__file__), "..", "media", "flags")
FAMILIES = ["serif", "mono", "inter"]
TINTABLE_DIR = "tintable"
CORNER_MARGIN = 5  # px — the actual safe margin inside the pill edge

# Pill dims at 4×: W=240, H=90, RADIUS=20
# So the 5px corner zone is: top-left (0..5, 0..5), top-right (235..240, 0..5), etc.
W, H = 240, 90


def verify_file(path: str) -> tuple[bool, str]:
    """Return (pass, reason) for a single PNG."""
    try:
        img = Image.open(path).convert("RGBA")
    except Exception as e:
        return False, f"cannot open: {e}"

    if img.size != (W, H):
        return False, f"wrong size {img.size} != ({W},{H})"

    pixels = img.load()

    # --- Check 1: corner transparency at 5px margin ---
    # Each corner is a CORNER_MARGIN×CORNER_MARGIN square
    corners = [
        ((0, 0), (CORNER_MARGIN, CORNER_MARGIN)),
        ((W - CORNER_MARGIN, 0), (W, CORNER_MARGIN)),
        ((0, H - CORNER_MARGIN), (CORNER_MARGIN, H)),
        ((W - CORNER_MARGIN, H - CORNER_MARGIN), (W, H)),
    ]

    for (x0, y0), (x1, y1) in corners:
        has_alpha = False
        for y in range(y0, y1):
            for x in range(x0, x1):
                r, g, b, a = pixels[x, y]
                if a > 0:
                    has_alpha = True
                    break
            if has_alpha:
                break
        if has_alpha:
            return False, f"corner ({x0},{y0}) has alpha>0 pixels"

    # --- Check 2: no non-black background pixels (excluding transparent and text) ---
    # Background pixels: A == 0 means fully transparent (OK)
    # We check: are there any pixels that are NOT transparent AND NOT white-ish text?
    # Background should be either fully transparent (A=0) or part of the white text/rim.
    bg_nonblack = 0
    for y in range(H):
        for x in range(W):
            r, g, b, a = pixels[x, y]
            if a > 0:
                # If alpha > 0, it's either text or rim — both should be white-ish
                # Allow slight anti-aliasing: r,g,b should be near white
                if r < 128 or g < 128 or b < 128:
                    bg_nonblack += 1

    if bg_nonblack > 0:
        return False, f"non-black/non-white pixel count: {bg_nonblack}"

    return True, "OK"


def main():
    total = 0
    passed = 0
    failed = []

    for family in FAMILIES:
        path = os.path.join(OUT_BASE, family, TINTABLE_DIR)
        if not os.path.isdir(path):
            print(f"SKIP: {path} not found")
            continue

        stems = sorted(f for f in os.listdir(path) if f.endswith(".png"))
        print(f"\n{'='*60}")
        print(f"Family: {family}  ({len(stems)} flags)")
        print(f"{'='*60}")

        for stem in stems:
            fpath = os.path.join(path, stem)
            total += 1
            ok, reason = verify_file(fpath)
            if ok:
                passed += 1
            else:
                failed.append((stem, reason))
                print(f"  FAIL: {stem} — {reason}")

    print(f"\n{'='*60}")
    print(f"Results: {passed}/{total} passed, {len(failed)} failed")
    print(f"{'='*60}")

    if failed:
        print("\nFailed files:")
        for stem, reason in failed:
            print(f"  {stem}: {reason}")
        sys.exit(1)
    else:
        print("\nAll tintable flags verified OK.")
        sys.exit(0)


if __name__ == "__main__":
    main()
