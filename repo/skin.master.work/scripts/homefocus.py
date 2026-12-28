# -*- coding: utf-8 -*-
"""0.75.8: where the focus is when Kodi starts: the start tab in the menu bar in use, then the first row of that tab.

Home.xml chooses the start tab when it opens, but the rows are not there yet then, so the focus stayed on the menu bar.
This waits for the first row and goes there, once per Kodi start. It stops as soon as somebody uses the remote."""
import xbmc
import xbmcgui

HOME = xbmcgui.Window(10000)
DOCKS = {"right": 9001, "bottom": 9002, "top": 9003}
SETTLE = 15                                             # 0.78.6: seconds the focus is kept there while rows load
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


ROWS = tuple(range(8101, 8121)) + tuple(range(8201, 8221))


def first_row():
    for c in ROWS:
        if cond(f"Control.IsVisible({c}) + Integer.IsGreater(Container({c}).NumItems,0)"):
            return c
    return 0


def run():
    """0.78.5: always on the first widget (its first card) when Kodi starts - also when no start tab was chosen or the
    focus is not on the menu bar yet; it only gives up when the remote is used meanwhile."""
    mon = xbmc.Monitor()
    on_top = "Window.IsActive(home) + !System.HasModalDialog + !System.HasVisibleModalDialog"
    waited = 0
    while not cond(on_top) and waited < 3000:           # Home itself (after the intro, the setup assistant: 10 minutes)
        waited += 1
        if mon.waitForAbort(0.2):
            return
    if xbmc.getInfoLabel("Skin.String(masterwork.homepos)").isdigit():
        select_start()
    since = 0.0
    placed = 0.0                                        # when the focus was put on the first widget
    for _ in range(WAIT * 5):
        if mon.waitForAbort(0.2):
            return
        since += 0.2
        if not cond(on_top):
            continue
        if since > 2 and not cond("System.IdleTime(%d)" % max(1, int(since) - 1)):
            return                                      # the remote was used: leave the focus alone
        row = first_row()
        if not row:
            continue
        # 0.78.6: the rows of the other tabs are built in the first seconds and a row that is filled again drops the
        # focus (kodi.log 2026-12-28: 8101 -> 9093 -> 9003 after 4 s) - so it is put back until the rows are quiet
        if any(cond(f"Control.HasFocus({c})") for c in ROWS):
            if placed and since - placed > SETTLE:
                return
            continue
        if placed and since - placed > SETTLE:
            return
        mon.waitForAbort(0.3)                           # let the row fill before it takes the focus
        xbmc.executebuiltin(f"Control.SetFocus({row},0,absolute)")
        if not cond(f"Control.HasFocus({row})"):
            tall = HOME.getProperty("masterwork.screen.portrait") == "true"
            xbmc.executebuiltin("SetFocus(9101)" if tall else "SetFocus(9100)")
        xbmc.log(f"[skin.master.work] homefocus: first widget ({row}){' again' if placed else ''}", xbmc.LOGINFO)
        placed = since


def start():
    import threading
    threading.Thread(target=run, daemon=True).start()
