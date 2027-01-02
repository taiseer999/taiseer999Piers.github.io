import masterwork_path  # noqa: F401 - first: our own modules before those of other add-ons
import xbmc, xbmcgui
from arabic import ar
MODES = [("", "Pure Black (OLED)"), ("hdr", "Accent HDR & Dolby Vision"), ("all", "Accent All Flags")]
cur = xbmc.getInfoLabel("Skin.String(masterwork.flagstyle)") or ""
pre = next((i for i, (val, _) in enumerate(MODES) if val == cur), 0)
idx = xbmcgui.Dialog().select(ar("Media Flag Style"), [ar(lbl) for _, lbl in MODES], preselect=pre)
if idx >= 0:
    val, lbl = MODES[idx]
    xbmc.executebuiltin(f"Skin.SetString(masterwork.flagstyle,{val})")
    xbmc.executebuiltin(f"Skin.SetString(masterwork.flagstyle.label,\"{ar(lbl)}\")")
