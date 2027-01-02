import masterwork_path  # noqa: F401 - first: our own modules before those of other add-ons
import xbmc, xbmcgui
from arabic import ar
DELAYS = [(3, "3 Seconds"), (5, "5 Seconds"), (7, "7 Seconds"), (10, "10 Seconds")]
cur = int(xbmc.getInfoLabel("Skin.String(masterwork.scroll.delay)") or "3")
pre = next((i for i, (val, _) in enumerate(DELAYS) if val == cur), 0)
idx = xbmcgui.Dialog().select(ar("Masterwork Scroll Delay"), [ar(lbl) for _, lbl in DELAYS], preselect=pre)
if idx >= 0:
    val, lbl = DELAYS[idx]
    xbmc.executebuiltin(f"Skin.SetString(masterwork.scroll.delay,{val})")
