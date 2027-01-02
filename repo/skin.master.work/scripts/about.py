"""About MasterWork: version, what it is, credits and where to find it - in one pop-up."""
import masterwork_path  # noqa: F401 - first: our own modules before those of other add-ons
import xbmc
import xbmcgui

from arabic import ar

HEADING = "MasterWork " + xbmc.getInfoLabel("System.AddonVersion(skin.master.work)")
nl = xbmc.getLanguage(xbmc.ISO_639_1) == "nl"
lines = [
    xbmc.getLocalizedString(31174),
    "",
    f"Kodi {xbmc.getInfoLabel('System.BuildVersionShort')}",
    "Skin: MasterWork " + xbmc.getInfoLabel("System.AddonVersion(skin.master.work)"),

    "",
    ("Code, nieuws en hulp: " if nl else ar("Code, news and help: ")) + "https://github.com/djdirty60/MasterWork",
    "",
    xbmc.getLocalizedString(31501),
    ("Licenties en naamsvermelding vind je onder Hulp en info > Licenties." if nl else ar("Licences and credits are under Help and info > Licences.")),
]
xbmcgui.Dialog().textviewer(HEADING, "\n".join(lines))
