import masterwork_path  # noqa: F401 - first: our own modules before those of other add-ons
import xbmc, xbmcgui
from arabic import ar
MODES = [("dec", "Decimal (1.85, 2.35, 2.39)"), ("rat", "Ratio Fractions (16:9, 4:3, 21:9)")]
cur = xbmc.getInfoLabel("Skin.String(masterwork.aspectformat)") or ""
pre = next((i for i, (val, _) in enumerate(MODES) if val == cur), 0)
idx = xbmcgui.Dialog().select(ar("Aspect Ratio Flag Format"), [ar(lbl) for _, lbl in MODES], preselect=pre)
if idx >= 0:
    val, lbl = MODES[idx]
    xbmc.executebuiltin(f"Skin.SetString(masterwork.aspectformat,{val})")
    xbmc.executebuiltin(f"Skin.SetString(masterwork.aspectformat.label,\"{ar(lbl)}\")")
