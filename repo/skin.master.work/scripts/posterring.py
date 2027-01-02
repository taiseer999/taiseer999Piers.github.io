# -*- coding: utf-8 -*-
"""Poster Ring Mode selector.

Reads Skin.String(PosterRingMode) and lets the user pick:
  0 – gradient (default): 2-color dominant gradient ring
  1 – accent: single-accent-color ring
  2 – off: disable the poster ring
"""
import masterwork_path  # noqa: F401 - first: our own modules before those of other add-ons
import xbmc
import xbmcgui

from arabic import ar

MODES = [
    ("gradient", "Poster Dominant Gradient"),   # gradient
    ("accent",   "Accent Color"),   # accent
    ("white",    "White Highlight"),   # white
    ("off",      "Off"),   # off
]

cur = xbmc.getInfoLabel("Skin.String(PosterRingMode)") or "gradient"
pre = next((i for i, (val, _) in enumerate(MODES) if val == cur), 0)
labels = [lbl for _, lbl in MODES]

idx = xbmcgui.Dialog().select(ar("Poster Ring Mode"), [ar(x) for x in labels], preselect=pre)
if idx >= 0:
    val, label = MODES[idx]
    xbmc.executebuiltin("Skin.SetString(PosterRingMode,{})".format(val))
