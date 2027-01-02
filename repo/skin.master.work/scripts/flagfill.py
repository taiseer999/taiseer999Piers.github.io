import masterwork_path  # noqa: F401 - first: our own modules before those of other add-ons
import xbmc, xbmcgui
from arabic import ar
MODES = [("", "Gradient"), ("solid", "Solid")]
cur = xbmc.getInfoLabel("Skin.String(masterwork.flagfill)") or ""
pre = next((i for i, (val, _) in enumerate(MODES) if val == cur), 0)
idx = xbmcgui.Dialog().select(ar("Media Flag Fill"), [ar(lbl) for _, lbl in MODES], preselect=pre)
if idx >= 0:
    val, lbl = MODES[idx]
    xbmc.executebuiltin(f"Skin.SetString(masterwork.flagfill,{val})")
    xbmc.executebuiltin(f"Skin.SetString(masterwork.flagfill.label,\"{ar(lbl)}\")")
