# -*- coding: utf-8 -*-
"""Settings > Help and info > Licences and credits: show them in a pop-up."""
import xbmc
import xbmcgui


def L(n):
    return xbmc.getLocalizedString(n)


DATA = [
    ("The Movie Database (TMDB)", 31513, "https://themoviedb.org"),
    ("Trakt", 31514, "https://trakt.tv"),
    ("TVmaze", 31515, "https://tvmaze.com"),
]
SOFTWARE = [
    ("Lucent (Upstream Base Skin, GPL-2.0-or-later)", 31524, "https://github.com/djdirty60/Lucent"),
    ("Kodi & Team Kodi Repo Resources", 31525, "https://github.com/xbmc/repo-resources"),
    ("YouTube", 31519, "https://github.com/anxdpanic/plugin.video.youtube"),
    ("Inter (SIL OFL 1.1)", 31523, "https://rsms.me"),
    ("IBM Plex Serif (SIL OFL 1.1)", 31523, "https://github.com/IBM/plex"),
    ("iMWritingMono Nerd Font (OFL 1.1 / MIT)", 31523, "https://github.com/ryanoasis/nerd-fonts"),
]


def block(title, rows):
    out = [f"[B][COLOR FF8F9BA6]{L(title)}[/COLOR][/B]", ""]
    for name, text, url in rows:
        name = L(name) if isinstance(name, int) else name
        out += [f"[B]{name}[/B]", L(text), f"[COLOR FF8F9BA6]{url}[/COLOR]", ""]
    return out


lines = [f"MasterWork {xbmc.getInfoLabel('System.AddonVersion(skin.master.work)')}", "", *block(31512, DATA), *block(31517, SOFTWARE)]
xbmcgui.Dialog().textviewer(L(31510), "[CR]".join(lines))
