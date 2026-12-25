# -*- coding: utf-8 -*-
"""0.75.6: never read the item under the cursor of a window that belongs to a script.

xbmc.getInfoLabel('ListItem...') reads the selected item of the window on top. Kodi does not lock that list: when the
script behind the window empties a long list at the same moment (AB Search All: about 1000 streams, filled again for every
source), Kodi's own thread and ours both free the same item and Kodi crashes (CGUIListItem::~CGUIListItem, twice on
2026-12-25). The helper reads such labels several times a second and has no use for the items of those windows, so with a
script window (id 13000-13099) on top a text about a ListItem is empty and a condition about one is false.

Importing this module replaces the two functions in this script only (every Kodi script has its own Python modules).
"""
import time

import xbmc
import xbmcgui

FIRST, LAST = 13000, 13099          # Kodi's ids for WindowXML / WindowXMLDialog of scripts
KEEP = 0.1                          # asking for the window waits for the screen: at most ten times a second
_state = {"t": -1.0, "script": False}
_label, _cond = xbmc.getInfoLabel, xbmc.getCondVisibility


def script_window():
    """A window or dialog of a script is on top."""
    now = time.monotonic()
    if now - _state["t"] >= KEEP:
        _state["script"] = (FIRST <= xbmcgui.getCurrentWindowDialogId() <= LAST
                            or FIRST <= xbmcgui.getCurrentWindowId() <= LAST)
        _state["t"] = now
    return _state["script"]


def label(text):
    return "" if "listitem" in text.lower() and script_window() else _label(text)


def cond(text):
    return False if "listitem" in text.lower() and script_window() else _cond(text)


xbmc.getInfoLabel, xbmc.getCondVisibility = label, cond
