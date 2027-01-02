import masterwork_path  # noqa: F401 - first: our own modules before those of other add-ons
import json, xbmc, xbmcgui
from arabic import ar
# the fonts of ABUKARIM Fonts have Arabic and Latin letters; the ones after them have Latin letters only
ITEMS = [("Default", "Monadi Poppins"), ("Mohand", "Mohand"), ("iPhone", "iPhone Arabic"), ("Tonos", "Tonos"),
         ("IBMPlexSerif", "IBM Plex Serif"), ("iMWriting", "iMWriting"), ("iMWritingPropo", "iMWriting Proportional"),
         ("iMWritingMono", "iMWriting Mono"), ("Inter", "Inter")]
LATIN = ("IBMPlexSerif", "iMWriting", "iMWritingPropo", "iMWritingMono", "Inter")
raw = xbmc.executeJSONRPC(json.dumps({"jsonrpc":"2.0","method":"Settings.GetSettingValue","params":{"setting":"lookandfeel.font"},"id":1}))
cur = json.loads(raw).get("result", {}).get("value", "Default")
pre = next((i for i, (fid, _) in enumerate(ITEMS) if fid == cur), 0)
idx = xbmcgui.Dialog().select(ar("Skin Font"), [lbl + ("  ·  " + ar("Latin letters only") if fid in LATIN else "") for fid, lbl in ITEMS], preselect=pre)
if idx >= 0:
    fid, lbl = ITEMS[idx]
    xbmc.executebuiltin(f"Skin.SetString(masterwork.fontset,{fid})")
    xbmc.executebuiltin(f"Skin.SetString(masterwork.fontset.label,{lbl})")
    xbmc.executeJSONRPC(json.dumps({"jsonrpc":"2.0","method":"Settings.SetSettingValue","params":{"setting":"lookandfeel.font","value":fid},"id":1}))
    xbmc.sleep(150)
    xbmc.executebuiltin("SetFocus(2207)")
