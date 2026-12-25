#!/usr/bin/env python3
"""Generate 4x-supersampled 272x144 toggle switch PNGs (ON, OFF, OFF-focused)."""
import os
from PIL import Image, ImageDraw

MEDIA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "media")
S = 4
W, H = 272 * S, 144 * S
R = 56 * S
RAD = 36 * S
CY = 72 * S

def save_4x(img, name):
    img.resize((272, 144), Image.LANCZOS).save(os.path.join(MEDIA, name), "PNG")

# 1. dlg32_toggle_on.png: pure white pill (tinted by colordiffuse=focus/on_focus) + transparent right-hand thumb cutout
on_img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
d = ImageDraw.Draw(on_img)
d.rounded_rectangle([4 * S, 16 * S, 267 * S, 127 * S], radius=R, fill=(255, 255, 255, 255))
d.ellipse([208 * S - RAD, CY - RAD, 208 * S + RAD, CY + RAD], fill=(0, 0, 0, 0))
save_4x(on_img, "dlg32_toggle_on.png")

# 2. dlg32_toggle_off.png: dark translucent track + subtle white rim + bright white left-hand thumb
off_img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
d = ImageDraw.Draw(off_img)
d.rounded_rectangle([4 * S, 16 * S, 267 * S, 127 * S], radius=R, fill=(255, 255, 255, 36))
d.rounded_rectangle([4 * S, 16 * S, 267 * S, 127 * S], radius=R, outline=(255, 255, 255, 115), width=8 * S)
d.ellipse([64 * S - RAD, CY - RAD, 64 * S + RAD, CY + RAD], fill=(255, 255, 255, 220))
save_4x(off_img, "dlg32_toggle_off.png")

# 3. dlg32_toggle_off_fo.png: dark track + white rim + bright white left-hand thumb (focused)
off_fo_img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
d = ImageDraw.Draw(off_fo_img)
d.rounded_rectangle([4 * S, 16 * S, 267 * S, 127 * S], radius=R, fill=(11, 17, 25, 95))
d.rounded_rectangle([4 * S, 16 * S, 267 * S, 127 * S], radius=R, outline=(255, 255, 255, 180), width=8 * S)
d.ellipse([64 * S - RAD, CY - RAD, 64 * S + RAD, CY + RAD], fill=(255, 255, 255, 255))
save_4x(off_fo_img, "dlg32_toggle_off_fo.png")

print("Generated toggle PNGs in:", MEDIA)
