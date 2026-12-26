# -*- coding: utf-8 -*-
"""0.76.0: the name of the chapter that plays, for the player menu: Window(home).Property(masterwork.chapter).

The names are inside the video file. Many files only have "Chapter 01" there, some in Chinese ("第 01 章"): that says no
more than the number the skin already shows, so such a name is left out, and so is a name in Chinese, Japanese or Korean.
"""
import re

import xbmc
import xbmcgui

HOME = xbmcgui.Window(10000)
PROP = "masterwork.chapter"
EMPTY = re.compile(r"^(?:chapter|chap|ch|scene|kapitel|chapitre|cap[ií]tulo|capitolo|hoofdstuk|глава|الفصل|فصل)?[\W\d_]*$", re.IGNORECASE)
EAST_ASIAN = re.compile("[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff]")


def useful(name):
    return "" if EMPTY.match(name.strip()) or EAST_ASIAN.search(name) else name.strip()


def tick():
    name = useful(xbmc.getInfoLabel("Player.ChapterName"))
    if HOME.getProperty(PROP) != name:
        HOME.setProperty(PROP, name)
