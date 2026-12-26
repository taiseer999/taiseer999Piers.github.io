# -*- coding: utf-8 -*-
"""0.75.8: where the focus is when Kodi starts: the start tab in the menu bar in use, then the first row of that tab.

Home.xml chooses the start tab when it opens, but the rows are not there yet then, so the focus stayed on the menu bar.
This waits for the first row and goes there, once per Kodi start. It stops as soon as somebody uses the remote."""
import xbmc
import xbmcgui

HOME = xbmcgui.Window(10000)
DOCKS = {"right": 9001, "bottom": 9002, "top": 9003}
WAIT = 60                                               # seconds for the first row (a slow add-on on a cold start)


def cond(text):
    return xbmc.getCondVisibility(text)


def dock():
    return DOCKS.get(xbmc.getInfoLabel("Skin.String(masterwork.menubar.corner)"), 9000)


def select_start(wait=True):
    pos = xbmc.getInfoLabel("Skin.String(masterwork.homepos)")
    if pos.isdigit():
        xbmc.executebuiltin(f"Control.SetFocus({dock()},{pos},absolute)", wait)
    return pos


def run():
    mon = xbmc.Monitor()
    on_top = "Window.IsActive(home) + !System.HasModalDialog + !System.HasVisibleModalDialog"
    waited = 0
    while not cond(on_top) and waited < 3000:           # Home itself (after the intro, the setup assistant: 10 minutes)
        waited += 1
        if mon.waitForAbort(0.2):
            return
    bar = dock()
    pos = xbmc.getInfoLabel("Skin.String(masterwork.homepos)")
    if not pos.isdigit() or not cond(f"Control.HasFocus({bar})"):
        return
    if xbmc.getInfoLabel(f"Container({bar}).CurrentItem") != str(int(pos) + 1):
        if waited < 25 and not cond("System.IdleTime(1)"):
            return
        select_start()
    tall = HOME.getProperty("masterwork.screen.portrait") == "true"
    rows = (8101, 8201)
    for _ in range(WAIT * 5):
        if mon.waitForAbort(0.2):
            return
        if not cond(on_top):
            continue
        if not cond(f"Control.HasFocus({bar})") or xbmc.getInfoLabel(f"Container({bar}).CurrentItem") != str(int(pos) + 1):
            return                                      # the user went somewhere: leave the focus alone
        if any(cond(f"Control.IsVisible({c}) + Integer.IsGreater(Container({c}).NumItems,0)") for c in rows):
            xbmc.executebuiltin("SetFocus(9101)" if tall else "SetFocus(9100)")
            xbmc.log("[skin.master.work] homefocus: first row", xbmc.LOGINFO)
            return


def start():
    import threading
    threading.Thread(target=run, daemon=True).start()
