# -*- coding: utf-8 -*-
"""MasterWork: OK on a film or episode in a Kodi list (an add-on folder, the video lists).

Started by the OK key from a small keymap (see keymap.py) only when you chose in Skin settings that a film or an
episode first opens its page. Everything else gets the normal OK back.
"""
import xbmc


def main():
    if xbmc.getSkinDir() != "skin.master.work":         # 3.0.4 (#37): an old MasterWork keymap under another skin
        xbmc.executebuiltin("Action(Select)")
        return
    dbtype = xbmc.getInfoLabel("ListItem.DBType")
    page = ((dbtype == "movie" and xbmc.getCondVisibility("Skin.HasSetting(masterwork.ok.movie.page)"))
            or (dbtype == "episode" and xbmc.getCondVisibility("Skin.HasSetting(masterwork.ok.episode.page)")))
    xbmc.executebuiltin("Action(Info)" if page else "Action(Select)")


main()
