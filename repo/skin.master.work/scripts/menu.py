# -*- coding: utf-8 -*-
"""MasterWork: edit the side menu (tabs) and the widgets of every tab.

RunScript(special://skin/scripts/menu.py)          open the editor
RunScript(special://skin/scripts/menu.py,init)     write the default menu if there is none yet
RunScript(special://skin/scripts/menu.py,reset)    ask, then restore the default menu

Everything is stored in skin strings (see gen_home.py for the names), so Home.xml can read it.
"""
import masterwork_path  # noqa: F401 - first: our own modules before those of other add-ons
import json
import os
import re
import sys
import urllib.parse

import xbmc
from arabic import AR, ar
import xbmcaddon
import xbmcgui
import xbmcvfs

import direct

VERSION = "1"
NTABS = 12
NWIDGETS = 15
HEADING = "MasterWork"

# ----------------------------------------------------------------------------- texts
_NL = xbmc.getLanguage(xbmc.ISO_639_1) == "nl"
T = {
    "menu": ("Menu and widgets", "Menu en widgets"),
    "add_tab": ("+ Add a tab", "+ Tab toevoegen"),
    "reset": ("Restore the default menu", "Standaardmenu herstellen"),
    "reset_q": ("Restore the default menu? Your own tabs and widgets will be removed.",
                "Standaardmenu herstellen? Je eigen tabs en widgets worden verwijderd."),
    "widgets_n": ("{0} widgets", "{0} widgets"),
    "no_widgets": ("no widgets (shows the start tab's)", "geen widgets (toont die van de start-tab)"),
    "start": ("start tab", "start-tab"),
    "manage_widgets": ("Widgets on this tab", "Widgets op deze tab"),
    "rename": ("Name", "Naam"),
    "tab_icon": ("Icon", "Pictogram"),
    "action": ("When clicked", "Bij klikken"),
    "up": ("Move up", "Omhoog"),
    "down": ("Move down", "Omlaag"),
    "make_start": ("Make this the start tab", "Maak dit de start-tab"),
    "remove_tab": ("Remove this tab", "Deze tab verwijderen"),
    "remove_tab_q": ("Remove the tab \"{0}\" and its widgets?", "De tab \"{0}\" en zijn widgets verwijderen?"),
    "max_tabs": ("You can have at most {0} tabs.", "Je kunt maximaal {0} tabs hebben."),
    "max_widgets": ("A tab can have at most {0} widgets.", "Een tab kan maximaal {0} widgets hebben."),
    "add_widget": ("+ Add a widget", "+ Widget toevoegen"),
    "style": ("Style", "Stijl"),
    "sort": ("Sort", "Sorteren"),
    "limit": ("Number of titles", "Aantal titels"),
    "title_img": ("Title picture (instead of the name)", "Titelafbeelding (in plaats van de naam)"),
    "bg_img": ("Background while in this row", "Achtergrond in deze rij"),
    "title_hide": ("Hide the title of this row", "Titel van deze rij verbergen"),
    "title_show": ("Show the title of this row again", "Titel van deze rij weer tonen"),
    "own_set": ("your own", "eigen"),
    "own_none": ("none", "geen"),
    "img_file": ("Choose a picture…", "Kies een afbeelding…"),
    "img_url": ("Type an address (http… or a path)…", "Adres typen (http… of een pad)…"),
    "img_none": ("No picture of my own", "Geen eigen afbeelding"),
    "icon_own": ("Picture of my own…", "Eigen afbeelding…"),
    "edit_services": ("Choose the streaming services…", "Streamingdiensten kiezen…"),
    "same_changed": ("Also changed on {0} other tab(s) with the same widget", "Ook aangepast op {0} andere tab(s) met dezelfde widget"),
    "poster": ("Posters", "Posters"),
    "land": ("Landscape", "Liggend"),
    "icon": ("Icons", "Iconen"),
    "remove_widget": ("Remove this widget", "Deze widget verwijderen"),
    "src_trakt": ("Trakt lists (liked or your own)", "Trakt-lijsten (leuk gevonden of eigen)"),
    "src_library": ("Kodi library", "Kodi-bibliotheek"),
    "src_browse": ("Browse an add-on…", "Bladeren in een add-on…"),
    "src_type": ("Type a path…", "Pad zelf typen…"),
    "use_folder": ("✔ Use this folder: {0}", "✔ Deze map gebruiken: {0}"),
    "empty_folder": ("This folder is empty or could not be opened.", "Deze map is leeg of kon niet worden geopend."),
    "loading": ("Loading…", "Laden…"),
    "act_widgets": ("Show the widgets of this tab", "De widgets van deze tab tonen"),
    "act_window": ("Open a Kodi screen…", "Een Kodi-scherm openen…"),
    "act_folder": ("Open a folder of an add-on…", "Een map van een add-on openen…"),
    "act_addon": ("Start an add-on…", "Een add-on starten…"),
    "act_fav": ("Open a favourite…", "Een favoriet openen…"),
    "act_type": ("Type a Kodi command…", "Zelf een Kodi-opdracht typen…"),
    "no_favs": ("You have no favourites yet.", "Je hebt nog geen favorieten."),
    "saved": ("Saved", "Opgeslagen"),
    "new_tab": ("New tab", "Nieuwe tab"),
    # default tab names
    "t_search": ("Search", "Zoeken"),
    "t_home": ("Home", "Start"),
    "t_movies": ("Movies", "Films"),
    "t_shows": ("TV shows", "Series"),
    "t_library": ("Library", "Bibliotheek"),
    "t_addons": ("Add-ons", "Add-ons"),
    "t_favourites": ("Playlists", "Afspeellijsten"),
    "t_calendar": ("Calendar", "Kalender"),
    "t_sport": ("Sport", "Sport"),
    "t_tv": ("TV", "TV"),
    "t_settings": ("Settings", "Instellingen"),
    "t_power": ("Power", "Afsluiten"),
    # widget names
    "w_nextup": ("Continue watching · Shows", "Verder kijken · Series"),
    "w_ondeck": ("Continue watching · Movies", "Verder kijken · Films"),
    "w_trend_m": ("Trending movies", "Trending films"),
    "w_trend_s": ("Trending shows", "Trending series"),
    "w_pop_m": ("Popular movies", "Populaire films"),
    "w_pop_s": ("Popular shows", "Populaire series"),
    "w_ant_m": ("Most anticipated movies", "Meest verwachte films"),
    "w_ant_s": ("Most anticipated shows", "Meest verwachte series"),
    "w_box": ("Box office", "Box office"),
    "w_wl_m": ("Watchlist · Movies", "Kijklijst · Films"),
    "w_wl_s": ("Watchlist · Shows", "Kijklijst · Series"),
    "w_upcoming": ("Upcoming episodes", "Binnenkort: afleveringen"),
    "w_new_s": ("New shows", "Nieuwe series"),
    "w_recent_m": ("Recently added movies", "Recent toegevoegde films"),
    "w_recent_e": ("Recently added episodes", "Recent toegevoegde afleveringen"),
    "w_inprog_s": ("Shows in progress", "Series die je kijkt"),
    "w_all_m": ("All movies", "Alle films"),
    "w_all_s": ("All shows", "Alle series"),
    # genres
    "g_comedy": ("Comedy", "Comedie"),
    "g_horror": ("Horror", "Horror"),
    "g_thriller": ("Thriller", "Thriller"),
    "g_romance": ("Romance", "Romance"),
    "g_mystery": ("Mystery", "Mysterie"),
    "g_kids_animated": ("Kids & Animated", "Kinderen & Geanimeerd"),
    # Kodi screens
    "k_library": ("Video library", "Videobibliotheek"),
    "k_lib_m": ("Library · Movies", "Bibliotheek · Films"),
    "k_lib_s": ("Library · Shows", "Bibliotheek · Series"),
    "k_files": ("Video files", "Videobestanden"),
    "k_addons": ("Add-on browser", "Add-ons"),
    "k_vaddons": ("Video add-ons", "Video-add-ons"),
    "k_favs": ("Favourites", "Favorieten"),
    "k_settings": ("Settings", "Instellingen"),
    "k_skinsettings": ("Skin settings", "Skin-instellingen"),
    "k_music": ("Music", "Muziek"),
    "k_pictures": ("Pictures", "Foto's"),
    "k_power": ("Power menu", "Afsluitmenu"),
    # custom screen-row labels
    "lbl_dirs_m": ("Directors · Movies", "Regisseurs · Films"),
    "lbl_writers_m": ("Writers · Movies", "Schrijvers · Films"),
    "lbl_movie_sets": ("Movie sets", "Filmverzamelingen"),
}


def tr(key, *args):
    if isinstance(key, tuple):
        text = ar(key[1 if _NL else 0])
    else:
        text = T.get(key, key)
        if isinstance(text, tuple):
            text = ar(text[1 if _NL else 0])
    return text.format(*args) if args else text


# ----------------------------------------------------------------------------- skin strings
def get(name):
    return xbmc.getInfoLabel(f"Skin.String({name})")


def put(name, value, wait=False):
    value = (value or "").replace('"', "'")
    if value:
        xbmc.executebuiltin(f'Skin.SetString({name},"{value}")', wait)
    else:
        xbmc.executebuiltin(f"Skin.Reset({name})", wait)


def videos(path):
    return f"ActivateWindow(Videos,{path},return)"


SEARCH = "RunScript(special://skin/scripts/search.py)"   # 3.0.1: the search screen of MasterWork (#34)


def xsp(content, rules=None, order="title", direction=None, combine="and"):
    """A smart-playlist filter for a library path (videodb://…?xsp=…)."""
    if direction is None:
        direction = "descending" if order in ("rating", "dateadded", "lastplayed") else "ascending"
    data = {"type": content, "order": {"direction": direction,
                                       "method": order}}
    if rules:
        data["rules"] = {combine: [{"field": f, "operator": op, "value": [v] if v else []} for f, op, v in rules]}
    return urllib.parse.quote(json.dumps(data, separators=(",", ":")))


WIDGETS_LIBRARY = [                               # the Kodi library (works with every add-on that fills it)
    ("w_recent_m", "videodb://recentlyaddedmovies/", "poster"),
    ("w_recent_e", "videodb://recentlyaddedepisodes/", "land"),
    ("w_inprog_s", "videodb://inprogresstvshows/", "poster"),
    ("w_all_m", "videodb://movies/titles/", "poster"),
    ("w_all_s", "videodb://tvshows/titles/", "poster"),
    (("Random movies", "Willekeurige films"), "videodb://movies/titles/?xsp=" + xsp("movies", order="random"), "poster"),
    (("Unwatched movies", "Niet bekeken films"), "videodb://movies/titles/?xsp=" + xsp("movies", rules=[("playcount", "is", "0")], order="dateadded"), "poster"),
    (("Movies in progress", "Films die je kijkt"), "videodb://movies/titles/?xsp=" + xsp("movies", rules=[("inprogress", "true", "")], order="lastplayed"), "land"),
    # 2.1.17: one row with the new episodes of your library first and then where you stopped (any add-on that fills
    # the library: NLZiet, Videoland, MasterWork Video ...); the skin makes it itself (scripts/plugin.py)
    (("Episodes · New and continue", "Afleveringen · Nieuw en verder kijken"), "plugin://skin.master.work/?list=lib_continue_new", "land"),
    (("Episodes in progress", "Afleveringen die je kijkt"), "videodb://tvshows/titles/-1/-1/-1/?xsp=" + xsp("episodes", rules=[("inprogress", "true", "")], order="lastplayed"), "land"),
    (("Top rated movies", "Best beoordeelde films"), "videodb://movies/titles/?xsp=" + xsp("movies", order="rating"), "poster"),
    (("Random shows", "Willekeurige series"), "videodb://tvshows/titles/?xsp=" + xsp("tvshows", order="random"), "poster"),
    (("Unwatched shows", "Niet bekeken series"), "videodb://tvshows/titles/?xsp=" + xsp("tvshows", rules=[("playcount", "is", "0")], order="dateadded"), "poster"),
    (("Movie sets", "Filmreeksen"), "videodb://movies/sets/", "poster"),
    (("Movie genres", "Filmgenres"), "videodb://movies/genres/", "land"),
    (("TV genres", "Seriegenres"), "videodb://tvshows/genres/", "land"),
    (("Music videos", "Muziekvideo's"), "videodb://musicvideos/titles/", "land"),
    (("Recently added albums", "Recent toegevoegde albums"), "musicdb://recentlyaddedalbums/", "poster"),
    (("Recently played albums", "Recent afgespeelde albums"), "musicdb://recentlyplayedalbums/", "poster"),
    (("Most played albums", "Meest afgespeelde albums"), "musicdb://top100/albums/", "poster"),
    (("Random albums", "Willekeurige albums"), "musicdb://albums/?xsp=" + xsp("albums", order="random"), "poster"),
    (("Artists", "Artiesten"), "musicdb://artists/", "poster"),
    (("Video sources", "Videobronnen"), "sources://video/", "land"),
]
TL = "plugin://skin.master.work/?list="
WIDGETS_TMDB = [                                    # 3.0.10: rows the skin makes itself from TMDB (scripts/plugin.py)
    (("Films · In cinemas", "Films · In de bioscoop"), TL + "tmdb&path=movie/now_playing", "poster"),
    (("Films · Coming to cinemas", "Films · Binnenkort in de bioscoop"), TL + "tmdb&path=movie/upcoming", "poster"),
    (("TMDb · Watchlist · Films", "TMDb · Kijklijst · Films"), TL + "tmdbacct&what=watchlist/movies", "poster"),
    (("TMDb · Watchlist · Series", "TMDb · Kijklijst · Series"), TL + "tmdbacct&what=watchlist/tv", "poster"),
    (("TMDb · Rated · Films", "TMDb · Beoordeeld · Films"), TL + "tmdbacct&what=rated/movies", "poster"),
    (("TMDb · Rated · Series", "TMDb · Beoordeeld · Series"), TL + "tmdbacct&what=rated/tv", "poster"),
    (("TMDb · Favourites · Films", "TMDb · Favorieten · Films"), TL + "tmdbacct&what=favorite/movies", "poster"),
    (("TMDb · Favourites · Series", "TMDb · Favorieten · Series"), TL + "tmdbacct&what=favorite/tv", "poster"),
]
WIDGETS_OTHER = [
    (("Favourites", "Favorieten"), "favourites://", "land"),
    (("Video add-ons", "Video-add-ons"), "addons://sources/video/", "poster"),
    (("Program add-ons", "Programma-add-ons"), "addons://sources/executable/", "poster"),
    (("Music add-ons", "Muziek-add-ons"), "addons://sources/audio/", "poster"),
    (("Recently updated add-ons", "Recent bijgewerkte add-ons"), "addons://recently_updated/", "poster"),
    (("All installed add-ons", "Alle geïnstalleerde add-ons"), "addons://user/", "poster"),
    (("Installed video add-ons", "Geïnstalleerde video-add-ons"), "addons://user/xbmc.addon.video", "poster"),
    (("Installed program add-ons", "Geïnstalleerde programma-add-ons"), "addons://user/xbmc.addon.executable", "poster"),
    (("Add-ons with an update", "Add-ons met een update"), "addons://outdated/", "poster"),
    (("Add-ons to install: video", "Video-add-ons om te installeren"), "addons://repository/xbmc.addon.video", "poster"),
    (("Pictures", "Afbeeldingen"), "sources://pictures/", "land"),
    (("Music sources", "Muziekbronnen"), "sources://music/", "land"),
    (("TV channels", "TV-zenders"), "pvr://channels/tv/", "land"),
    (("Writers · Movies", "Schrijvers · Films"), "plugin://skin.master.work/?list=writers&kind=movies", "poster"),
    (("Writers · Series", "Schrijvers · Series"), "plugin://skin.master.work/?list=writers&kind=tvshows", "poster"),
    (("Directors · Movies", "Regisseurs · Films"), "plugin://skin.master.work/?list=directors&kind=movies", "poster"),
    (("Directors · Series", "Regisseurs · Series"), "plugin://skin.master.work/?list=directors&kind=tvshows", "poster"),
]
G = lambda en, nl: (en, nl)  # noqa: E731 - inline translation
ACTION_GROUPS = [
    (G("Video library", "Videobibliotheek"), "icons/library.png", [
        ("k_library", "icons/library.png", videos("videodb://")),
        (G("MasterWork search screen", "Zoekscherm van MasterWork"), "icons/search.png", SEARCH),
        (G("Search the library", "Bibliotheek doorzoeken"), "icons/search.png", "VideoLibrary.Search"),
        ("k_lib_m", "icons/movies.png", videos("videodb://movies/titles/")),
        ("k_lib_s", "icons/tv.png", videos("videodb://tvshows/titles/")),
        (G("Movie sets", "Filmreeksen"), "icons/movies.png", videos("videodb://movies/sets/")),
        (G("Movie genres", "Filmgenres"), "icons/movies.png", videos("videodb://movies/genres/")),
        (G("TV genres", "Seriegenres"), "icons/tv.png", videos("videodb://tvshows/genres/")),
        (G("Recently added movies", "Recent toegevoegde films"), "icons/movies.png", videos("videodb://recentlyaddedmovies/")),
        (G("Recently added episodes", "Recent toegevoegde afleveringen"), "icons/tv.png", videos("videodb://recentlyaddedepisodes/")),
        (G("Shows in progress", "Series die je kijkt"), "icons/tv.png", videos("videodb://inprogresstvshows/")),
        (G("Music videos", "Muziekvideo's"), "icons/music.png", videos("videodb://musicvideos/titles/")),
        ("k_files", "icons/files.png", videos("sources://video/")),
        (G("Video playlists", "Video-afspeellijsten"), "icons/list.png", videos("special://videoplaylists/")),
        (G("Update video library", "Videobibliotheek bijwerken"), "icons/refresh.png", "UpdateLibrary(video)"),
        (G("Clean video library", "Videobibliotheek opschonen"), "icons/refresh.png", "CleanLibrary(video)"),
    ]),
    (G("Music and pictures", "Muziek en foto's"), "icons/music.png", [
        ("k_music", "icons/music.png", "ActivateWindow(Music)"),
        (G("Artists", "Artiesten"), "icons/music.png", "ActivateWindow(Music,musicdb://artists/,return)"),
        (G("Albums", "Albums"), "icons/music.png", "ActivateWindow(Music,musicdb://albums/,return)"),
        (G("Songs", "Nummers"), "icons/music.png", "ActivateWindow(Music,musicdb://songs/,return)"),
        (G("Music playlists", "Muziek-afspeellijsten"), "icons/list.png", "ActivateWindow(Music,special://musicplaylists/,return)"),
        (G("Update music library", "Muziekbibliotheek bijwerken"), "icons/refresh.png", "UpdateLibrary(music)"),
        ("k_pictures", "icons/pictures.png", "ActivateWindow(Pictures)"),
    ]),
    (G("Add-ons and favourites", "Add-ons en favorieten"), "icons/addons.png", [
        ("k_addons", "icons/addons.png", "ActivateWindow(AddonBrowser)"),
        ("k_vaddons", "icons/addons.png", videos("addons://sources/video/")),
        (G("Program add-ons", "Programma-add-ons"), "icons/addons.png", "ActivateWindow(Programs,addons://sources/executable/,return)"),
        (G("Music add-ons", "Muziek-add-ons"), "icons/music.png", "ActivateWindow(Music,addons://sources/audio/,return)"),
        (G("Install from zip file", "Installeren vanuit zip-bestand"), "icons/download.png", "InstallFromZip"),
        (G("Check for add-on updates", "Zoeken naar add-on-updates"), "icons/refresh.png", "UpdateAddonRepos"),
        ("k_favs", "icons/list.png", "ActivateWindow(Videos,special://videoplaylists/,return)"),
    ]),
    (G("Settings", "Instellingen"), "icons/settings.png", [
        ("k_settings", "icons/settings.png", "ActivateWindow(Settings)"),
        ("k_skinsettings", "icons/settings.png", "ActivateWindow(SkinSettings)"),
        (G("Player", "Speler"), "icons/play.png", "ActivateWindow(PlayerSettings)"),
        (G("Media", "Media"), "icons/library.png", "ActivateWindow(MediaSettings)"),
        (G("Interface", "Interface"), "icons/view.png", "ActivateWindow(InterfaceSettings)"),
        (G("Services", "Diensten"), "icons/globe.png", "ActivateWindow(ServiceSettings)"),
        (G("System", "Systeem"), "icons/settings.png", "ActivateWindow(SystemSettings)"),
        (G("Profiles", "Profielen"), "icons/user.png", "ActivateWindow(Profiles)"),
        (G("File manager", "Bestandsbeheer"), "icons/files.png", "ActivateWindow(FileManager)"),
        (G("System information", "Systeeminformatie"), "icons/info.png", "ActivateWindow(SystemInfo)"),
        (G("Event log", "Gebeurtenissenlogboek"), "icons/list.png", "ActivateWindow(EventLog)"),
        (G("Screen calibration", "Beeld kalibreren"), "icons/view.png", "ActivateWindow(ScreenCalibration)"),
    ] + [(G(f"{name} settings", f"{name}-instellingen"), "icons/settings.png", f"RunAddon({addon})")   # the box's own settings (network, updates ...)
         for addon, name in (("service.coreelec.settings", "CoreELEC"), ("service.libreelec.settings", "LibreELEC"))
         if xbmc.getCondVisibility(f"System.HasAddon({addon})")]),
    (G("Power and system", "Afsluiten en systeem"), "icons/power.png", [
        ("k_power", "icons/power.png", "ActivateWindow(ShutdownMenu)"),
        (G("Quit Kodi", "Kodi afsluiten"), "icons/power.png", "Quit"),
        (G("Restart device", "Apparaat herstarten"), "icons/refresh.png", "Reboot"),
        (G("Shut down device", "Apparaat uitzetten"), "icons/power.png", "Powerdown"),
        (G("Sleep", "Slaapstand"), "icons/power.png", "Suspend"),
        (G("Start screensaver", "Schermbeveiliging starten"), "icons/eye.png", "ActivateScreensaver"),
        (G("Log off profile", "Profiel afmelden"), "icons/user.png", "System.LogOff"),
        (G("Reload skin", "Skin herladen"), "icons/refresh.png", "ReloadSkin()"),
    ]),
]
# flat list, also used to describe an action
KODI_SCREENS = [entry for _g, _i, entries in ACTION_GROUPS for entry in entries]

ICONS = ["home", "search", "movies", "tv", "library", "star", "trakt", "favourites", "list", "eye", "play",
         "trailer", "calendar", "download", "addons", "folder", "files", "music", "pictures", "globe", "user",
         "bookmark", "info", "settings", "power"]
SHOW_WIDGETS = "SetFocus(9100)"


def widget(key, path, style):
    return {"label": tr(key), "path": path, "style": style}


def addon_widgets():
    """Rows shown when the Add-ons item is focused: video, program, music add-ons."""
    return [{"label": tr_pair(n), "path": p, "style": "land"} for n, p, _st in WIDGETS_OTHER[1:4]]


def tr_pair(pair):
    return pair[1] if _NL else ar(pair[0])


def _has_tmdb():
    return xbmc.getCondVisibility("System.HasAddon(plugin.video.themoviedb.helper)")


def _tmdb_widget(label, path, style):
    """A widget that only shows when TMDb Helper is installed."""
    return {"label": label, "path": path, "style": style, "tmdb": True}


def _genre_widget(content, genre, style="poster", order="random", rules=None, combine="and"):
    """A genre-filter widget for movies or tvshows.

    When *rules* is None a single-genre filter is built; otherwise the
    caller may pass a list of XSP rules (e.g. for multi-genre queries).
    """
    rules = rules or [("genre", "contains", genre)]
    path = f"videodb://{content}/titles/?xsp={xsp(content, rules=rules, order=order, combine=combine)}"
    return {"label": tr(genre), "path": path, "style": style}


MENU_FILE = "special://home/addons/skin.master.work/extras/abukarim_menu.json"


def abukarim_menu():
    """The ABUKARIM menu (made from the Arctic Fuse 3 shortcuts and the TMDb Helper nodes), or {} when the file is not there."""
    try:
        with open(xbmcvfs.translatePath(MENU_FILE), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError) as error:
        xbmc.log(f"[skin.master.work] menu: {error}", xbmc.LOGWARNING)
        return {}


def abukarim_tabs():
    """(tabs, start) of the ABUKARIM menu; tabs of add-ons that are not installed are left out. None without TMDb Helper."""
    data = abukarim_menu() if _has_tmdb() else {}
    tabs = []
    for tab in data.get("tabs") or []:
        if tab.get("needs") and not xbmc.getCondVisibility(f"System.HasAddon({tab['needs']})"):
            continue
        widgets = addon_widgets() if tab.get("addons") else [dict(w) for w in tab["widgets"]]
        tabs.append({"label": tab["label"], "icon": tab["icon"], "action": tab["action"], "widgets": widgets})
    return (tabs, data["start"]) if tabs else None


def abukarim_power():
    """The own buttons of the power menu, only when there are none yet."""
    if any(get(f"masterwork.pm.c{n}.action") for n in range(1, 7)):
        return
    for n, (text, action) in enumerate((abukarim_menu().get("power") or [])[:6], start=1):
        if "plugin://" in action and not xbmc.getCondVisibility(f"System.HasAddon({action.split('plugin://', 1)[1].split('/')[0]})"):
            continue
        put(f"masterwork.pm.c{n}.label", text)
        put(f"masterwork.pm.c{n}.action", action)


def plain_tabs():
    """The ABUKARIM menu, or without TMDb Helper the default menu of MasterWork."""
    return abukarim_tabs() or library_tabs()


def library_tabs(has_tmdb=None):
    """The default menu without a video add-on: the Kodi library, search, add-ons and favourites."""
    rows = {p: (n, st) for n, p, st in WIDGETS_LIBRARY}

    def row(path):
        name, style = rows[path]
        return {"label": tr(name), "path": path, "style": style}

    by_en = {(n if isinstance(n, tuple) else T[n])[0]: p for n, p, _s in WIDGETS_LIBRARY}
    pick = by_en.__getitem__                          # a library row by its English name

    has_tmdb = _has_tmdb() if has_tmdb is None else has_tmdb

    # ---- Home tab: 15 widgets ----
    home = [
        row("videodb://recentlyaddedmovies/"),                     # 1  Recently Added Movies (poster)
        row("videodb://recentlyaddedepisodes/"),                   # 2  Recently Added Episodes (land)
        # 3  Popular Movies (TMDb check)
        _tmdb_widget(tr("w_pop_m"), "plugin://skin.master.work/?list=tmdb&path=movie/popular", "poster") if has_tmdb else None,
        # 4  Horror Movies (random)
        _genre_widget("movies", "Horror", order="random"),
        # 5  Horror Best (genre 27, TMDb check)
        _tmdb_widget(tr(("Horror Best", "Horror Best")), "plugin://skin.master.work/?list=tmdb&path=genre/movie/27", "poster") if has_tmdb else None,
        # 6  Mystery Movies (random)
        _genre_widget("movies", "Mystery", order="random"),
        # 7  Popular Mystery (genre 9648, TMDb check)
        _tmdb_widget(tr(("Popular Mystery Movies", "Populaire Mysteryfilms")), "plugin://skin.master.work/?list=tmdb&path=genre/movie/9648", "poster") if has_tmdb else None,
        # 8  Mystery TV Shows (random)
        _genre_widget("tvshows", "Mystery", order="random"),
        # 9  Award Winning (top_rated, TMDb check)
        _tmdb_widget(tr(("Award Winning", "Award Winnaars")), "plugin://skin.master.work/?list=tmdb&path=movie/top_rated", "poster") if has_tmdb else None,
        # 10 Random Movies
        row(pick("Random movies")),
        # 11 Random TV Shows
        row(pick("Random shows")),
        # 12 Tags (videodb, land, random)
        {"label": tr(("Tags", "Labels")), "path": "videodb://movies/tags/", "style": "land", "sort": "random"},
        # 13 Collections (videodb, poster, random)
        {"label": tr(("Collections", "Collecties")), "path": "videodb://movies/sets/", "style": "poster", "sort": "random"},
        # 14 Romance (random)
        _genre_widget("movies", "Romance", order="random"),
        # 15 Comedy (random)
        _genre_widget("movies", "Comedy", order="random"),
    ]
    home = [w for w in home if w is not None]

    # ---- Movies tab: 10 widgets ----
    movies = [
        # 1  Continue Watching (videodb, poster)
        {"label": tr(("Continue Watching for You", "Ga Door voor Jou")), "path": "videodb://movies/titles/?xsp=" + xsp("movies", rules=[("inprogress", "true", "")], order="lastplayed"), "style": "poster"},
        # 2  Recently Added (videodb, poster)
        row("videodb://recentlyaddedmovies/"),
        # 3  Horror (random)
        _genre_widget("movies", "Horror", order="random"),
        # 4  Thriller (random)
        _genre_widget("movies", "Thriller", order="random"),
        # 5  Kids & Animated (random)
        _genre_widget("movies", "Kids & Animated", rules=[("genre", "contains", "Animation"), ("genre", "contains", "Family")], order="random", combine="or"),
        # 6  Directors (skin.master.work plugin, poster, random)
        {"label": tr("lbl_dirs_m"), "path": "plugin://skin.master.work/?list=directors&kind=movies", "style": "poster", "sort": "random", "limit": "9999"},
        # 7  Writers (skin.master.work plugin, poster, random)
        {"label": tr("lbl_writers_m"), "path": "plugin://skin.master.work/?list=writers&kind=movies", "style": "poster", "sort": "random", "limit": "9999"},
        # 8  Genres (videodb, poster, random)
        {"label": tr(("Genres", "Genres")), "path": "videodb://movies/genres/", "style": "poster", "sort": "random"},
        # 9  Tags (videodb, poster, random)
        {"label": tr(("Tags", "Labels")), "path": "videodb://movies/tags/", "style": "poster", "sort": "random"},
        # 10 Sets (videodb, poster, random)
        {"label": tr("lbl_movie_sets"), "path": "videodb://movies/sets/", "style": "poster", "sort": "random"},
    ]

    # ---- TV Shows tab: 10 widgets ----
    shows = [
        # 1  Continue Watching (videodb, poster)
        row("videodb://inprogresstvshows/"),
        # 2  Recently Added TV Shows (XSP playlist, poster)
        {"label": tr(("Recently Added TV Shows", "Nieuw Toegevoegd TV")), "path": "special://skin/extras/widgetplaylists/recent_tvshows.xsp", "style": "poster"},
        # 3  Recently Added Episodes (videodb, land)
        row("videodb://recentlyaddedepisodes/"),
        # 4  Popular & Trending (TMDb check)
        _tmdb_widget(tr("w_trend_s"), "plugin://skin.master.work/?list=tmdb&path=tv/popular", "poster") if has_tmdb else None,
        # 5  Bingeworthy (numepisodes > 12, land, random)
        {"label": tr(("Bingeworthy Shows", "Binge-Watch Series")), "path": "videodb://tvshows/titles/?xsp=" + xsp("tvshows", rules=[("numepisodes", "greaterthan", "12")], order="random"), "style": "land"},
        # 6  Horror TV (random)
        _genre_widget("tvshows", "Horror", order="random"),
        # 7  Underrated & Hidden Gems (discover, TMDb check)
        _tmdb_widget(tr(("Underrated & Hidden Gems", "Ondergewaardeerd & Verborgen Schatten")), "plugin://skin.master.work/?list=tmdb&path=discover/tv?vote_average.lt=6.5&sort_by=vote_count.desc", "poster") if has_tmdb else None,
        # 8  We're Waiting… (dateadded ascending, poster)
        {"label": tr(("We're Waiting…", "We're Waiting…")), "path": "videodb://tvshows/titles/?xsp=" + xsp("tvshows", order="dateadded", direction="ascending"), "style": "poster"},
        # 9  Top Rated TV (top_rated, land, TMDb check)
        _tmdb_widget(tr(("Top Rated TV", "Hoogst Gewaardeerde Series")), "plugin://skin.master.work/?list=tmdb&path=tv/top_rated", "land") if has_tmdb else None,
        # 10 Classics (year ascending, poster)
        {"label": tr(("Classics", "Klassiekers")), "path": "videodb://tvshows/titles/", "style": "poster", "sort": "year_asc"},
    ]
    shows = [w for w in shows if w is not None]

    def tab(key, icon, action, widgets=None):
        return {"label": tr(key), "icon": f"icons/{icon}.png", "action": action, "widgets": widgets or []}

    return [
        tab("t_search", "search", SEARCH),
        tab("t_home", "home", SHOW_WIDGETS, home),
        tab("t_movies", "movies", videos("videodb://movies/titles/"), movies),
        tab("t_shows", "tv", videos("videodb://tvshows/titles/"), shows),
        tab("t_addons", "addons", "ActivateWindow(AddonBrowser)", addon_widgets()),
        tab("t_favourites", "list", "ActivateWindow(Videos,special://videoplaylists/,return)"),
        tab("t_settings", "settings", "ActivateWindow(Settings)"),
        tab("t_power", "power", "ActivateWindow(ShutdownMenu)"),
    ], 2


def default_tabs():
    """The default menu with the Kodi library rows."""
    return plain_tabs()


def own_rows(tabs):
    """The rows of the menu, without the add-on rows an Add-ons item always gets."""
    return [w for tab in tabs for w in tab["widgets"] if not w["path"].startswith(("addons://", "favourites://"))]


# ----------------------------------------------------------------------------- load / save
class Menu:
    def __init__(self):
        self.snapshot = {}
        self.tabs = []
        for t in range(1, NTABS + 1):
            label = self._read(f"masterwork.tab{t}.label")
            if not label:
                continue
            widgets = []
            for w in range(1, NWIDGETS + 1):
                path = self._read(f"masterwork.tab{t}.w{w}.path")
                if path:
                    widgets.append({"label": self._read(f"masterwork.tab{t}.w{w}.label"), "path": path,
                                    "style": self._read(f"masterwork.tab{t}.w{w}.style") or "poster",
                                    "sort": self._read(f"masterwork.tab{t}.w{w}.sort"),
                                    "limit": self._read(f"masterwork.tab{t}.w{w}.limit"),
                                    "timg": self._read(f"masterwork.tab{t}.w{w}.timg"), "bg": self._read(f"masterwork.tab{t}.w{w}.bg"),
                                    "notitle": self._read(f"masterwork.tab{t}.w{w}.notitle"),
                                    "folder": self._read(f"masterwork.tab{t}.w{w}.folder")})
            self.tabs.append({"label": label, "icon": self._read(f"masterwork.tab{t}.icon"),
                              "action": self._read(f"masterwork.tab{t}.action"), "widgets": widgets,
                              "actionlabel": self._read(f"masterwork.tab{t}.actionlabel"),
                              "slot": t})
        # remember the start tab by object, so it follows moves
        start_slot = self._read("masterwork.hometab")
        self.start = None
        for tab in self.tabs:
            if str(tab["slot"]) == start_slot:
                self.start = tab
        for name in [f"masterwork.home.w{w}.{p}" for w in range(1, NWIDGETS + 1) for p in ("label", "path", "style", "sort", "limit", "timg", "bg", "notitle", "folder")] + ["masterwork.homepos"]:
            self._read(name)
        self.had_rows = bool(own_rows(self.tabs))

    def _read(self, name):
        value = get(name)
        self.snapshot[name] = value
        return value

    def set_defaults(self):
        tabs, start_index = default_tabs()
        self.tabs = tabs
        self.start = tabs[start_index - 1]

    def start_tab(self):
        if self.start in self.tabs:
            return self.start
        for tab in self.tabs:
            if tab["action"] == SHOW_WIDGETS:
                return tab
        for tab in self.tabs:
            if tab["widgets"]:
                return tab
        return self.tabs[0] if self.tabs else None

    def save(self):
        wanted = {}
        for t in range(1, NTABS + 1):
            tab = self.tabs[t - 1] if t <= len(self.tabs) else None
            wanted[f"masterwork.tab{t}.label"] = tab["label"] if tab else ""
            wanted[f"masterwork.tab{t}.icon"] = tab["icon"] if tab else ""
            wanted[f"masterwork.tab{t}.action"] = tab["action"] if tab else ""
            wanted[f"masterwork.tab{t}.actionlabel"] = tab.get("actionlabel", "") if tab else ""
            for w in range(1, NWIDGETS + 1):
                wd = tab["widgets"][w - 1] if tab and w <= len(tab["widgets"]) else None
                for p in ("label", "path", "style", "sort", "limit", "timg", "bg", "notitle", "folder"):
                    wanted[f"masterwork.tab{t}.w{w}.{p}"] = wd.get(p, "") if wd else ""
        start = self.start_tab()
        start_index = self.tabs.index(start) if start else -1
        wanted["masterwork.hometab"] = str(start_index + 1) if start else ""
        wanted["masterwork.homepos"] = str(start_index) if start else ""
        for w in range(1, NWIDGETS + 1):
            wd = start["widgets"][w - 1] if start and w <= len(start["widgets"]) else None
            for p in ("label", "path", "style", "sort", "limit", "timg", "bg", "notitle", "folder"):
                wanted[f"masterwork.home.w{w}.{p}"] = wd.get(p, "") if wd else ""
        wanted["masterwork.menu.version"] = VERSION
        # 0.78.8: you took the last row away yourself: ensure_rows() must not bring the default ones back
        has_rows = bool(own_rows(self.tabs))
        if has_rows or self.had_rows:
            wanted["masterwork.menu.norows"] = "" if has_rows else "1"
        self.had_rows = has_rows

        changes = [(k, v) for k, v in wanted.items() if self.snapshot.get(k, get(k)) != v]
        progress = None
        if len(changes) > 30:
            try:
                progress = xbmcgui.DialogProgressBG()
                progress.create(HEADING, str(tr("menu") or ""))
            except Exception:
                progress = None
        last_idx = len(changes) - 1
        for n, (name, value) in enumerate(changes):
            put(name, value, wait=(n == last_idx))
            self.snapshot[name] = value
            if progress:
                progress.update(int(n * 100 / len(changes)))
        if progress:
            progress.close()
        direct.clear()
        for n, tab in enumerate(self.tabs, start=1):
            tab["slot"] = n


# ----------------------------------------------------------------------------- helpers
def clean(label):
    return re.sub(r"\[/?(COLOR|B|I|UPPERCASE|LOWERCASE|CAPITALIZE)[^\]]*\]", "", label or "").strip()


def jsonrpc(method, params):
    request = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    try:
        return json.loads(xbmc.executeJSONRPC(json.dumps(request))).get("result", {}) or {}
    except Exception as error:  # noqa: BLE001 - never crash the skin
        xbmc.log(f"[skin.master.work] menu.py {method} failed: {error}", xbmc.LOGWARNING)
        return {}


def busy(on):
    xbmc.executebuiltin("ActivateWindow(busydialognocancel)" if on else "Dialog.Close(busydialognocancel)")


def select(heading, labels, details=False, icons=None, label2s=None):
    items = []
    for n, label in enumerate(labels):
        item = xbmcgui.ListItem(str(label or ""), str((label2s[n] if label2s else "") or ""))
        if icons and icons[n]:
            item.setArt({"icon": icons[n], "thumb": icons[n]})
        items.append(item)
    return xbmcgui.Dialog().select(heading, items, useDetails=details)


def keyboard(heading, default=""):
    text = xbmcgui.Dialog().input(heading, default)
    return text.strip() if text else ""


def notify(text):
    xbmcgui.Dialog().notification(HEADING, text, xbmcgui.NOTIFICATION_INFO, 2500)


def video_addons(kinds=("xbmc.addon.video",)):
    """[(name, id, icon)] of the enabled add-ons of these kinds (video, and program add-ons where asked)."""
    busy(True)
    found = {}
    for kind in kinds:
        result = jsonrpc("Addons.GetAddons", {"type": kind, "enabled": True, "properties": ["name", "thumbnail"]})
        for a in result.get("addons", []) or []:
            found.setdefault(a.get("addonid"), a)
    busy(False)
    addons = sorted(found.values(), key=lambda a: a.get("name", "").lower())
    return [(clean(a.get("name")), a.get("addonid"), a.get("thumbnail")) for a in addons]


ALL_ADDONS = ("xbmc.addon.video", "xbmc.addon.executable")    # video and program add-ons (e.g. a dashboard)


def browse(heading):
    """Walk through add-on folders and return (label, path) of the chosen folder, or None."""
    addons = video_addons(ALL_ADDONS)
    if not addons:
        return None
    choice = select(heading, [a[0] for a in addons], True, [a[2] for a in addons])
    if choice < 0:
        return None
    stack = [(addons[choice][0], f"plugin://{addons[choice][1]}/")]
    while stack:
        name, path = stack[-1]
        busy(True)
        files = jsonrpc("Files.GetDirectory", {"directory": path, "media": "files",
                                               "properties": ["title", "thumbnail"]}).get("files", []) or []
        busy(False)
        folders = [f for f in files if f.get("filetype") == "directory" and f.get("file")]
        labels = [tr("use_folder", name)] + [clean(f.get("label") or f.get("title")) for f in folders]
        icons = [""] + [f.get("thumbnail", "") for f in folders]
        if not folders and len(stack) > 1 and not files:
            notify(tr("empty_folder"))
        choice = select(" / ".join(s[0] for s in stack), labels, True, icons)
        if choice < 0:
            stack.pop()
            continue
        if choice == 0:
            return name, path
        folder = folders[choice - 1]
        stack.append((clean(folder.get("label") or folder.get("title")), folder["file"]))
    return None


def pick_favourite():
    """A favourite that is a folder (a library node, an add-on folder, a smart playlist ...) as a widget: (name, path)."""
    favs = jsonrpc("Favourites.GetFavourites", {"properties": ["path", "window", "windowparameter", "thumbnail"]}).get("favourites") or []
    found = []
    for f in favs:
        path = f.get("windowparameter") if f.get("type") == "window" else f.get("path") if f.get("type") == "media" else ""
        path = (path or "").strip().strip('"')
        if path and not path.lower().startswith(("script://", "runscript")) and (path.endswith("/") or "://" in path or path.endswith(".xsp")):
            found.append((clean(f.get("title")), path, f.get("thumbnail") or "icons/favourites.png"))
    if not found:
        xbmcgui.Dialog().ok(HEADING, tr(G("None of your favourites is a folder that can be a widget (a library list, an add-on folder ...).",
                                          "Geen van je favorieten is een map die een widget kan zijn (een bibliotheeklijst, een map van een add-on ...).")))
        return None
    choice = select(tr(G("Favourites", "Favorieten")), [f[0] for f in found], True, [f[2] for f in found], [f[1] for f in found])
    return (found[choice][0], found[choice][1]) if choice >= 0 else None


def pick_playlist():
    found = []
    for folder in ("special://profile/playlists/video/", "special://profile/playlists/mixed/", "special://profile/playlists/music/"):
        files = jsonrpc("Files.GetDirectory", {"directory": folder, "media": "files"}).get("files", []) or []
        found += [(clean(f.get("label")), f.get("file")) for f in files if f.get("file", "").endswith((".xsp", ".m3u", ".m3u8"))]
    if not found:
        xbmcgui.Dialog().ok(HEADING, tr(G("You have no playlists yet. Make one in Kodi under Videos → Playlists.",
                                          "Je hebt nog geen afspeellijsten. Maak er een in Kodi via Video's → Afspeellijsten.")))
        return None
    choice = select(tr(G("Playlists", "Afspeellijsten")), [f[0] for f in found], True, ["icons/list.png"] * len(found))
    return found[choice] if choice >= 0 else None


# ----------------------------------------------------------------------------- editors
def pick_widget():
    sources = ["", "", tr("src_library"), tr("src_browse"), tr("src_type"),
               tr(G("Favourites and add-ons", "Favorieten en add-ons")), tr(G("A playlist…", "Een afspeellijst…")),
               tr(G("TMDb lists (cinema, your TMDb account)", "TMDb-lijsten (bioscoop, je TMDb-account)")), tr(G("One of your favourites…", "Een van je favorieten…")),
               tr(G("Stacked: the folder you are on in the row above", "Gestapeld: de map waar je op staat in de rij erboven"))]
    icons = ["icons/play.png", "icons/trakt.png", "icons/library.png", "icons/addons.png", "icons/list.png",
             "icons/favourites.png", "icons/list.png", "icons/star.png", "icons/favourites.png", "icons/layout.png"]
    # an add-on folder first (what you know from other skins); 0 and 1 were Seren's rows and lists (gone in 2.0)
    order = [3, 2, 9, 8, 5, 6, 7, 4]
    pick = select(tr("add_widget"), [sources[i] for i in order], True, [icons[i] for i in order])
    source = order[pick] if pick >= 0 else -1
    style = "poster"
    if source == 2:
        rows = WIDGETS_LIBRARY
        choice = select(tr("src_library"), [tr(k) for k, _p, _s in rows])
        if choice < 0:
            return None
        key, path, style = rows[choice]
        label = tr(key)
    elif source == 3:
        picked = browse(tr("src_browse"))
        if not picked:
            return None
        label, path = picked
    elif source == 5:
        choice = select(sources[5], [tr(k) for k, _p, _s in WIDGETS_OTHER])
        if choice < 0:
            return None
        key, path, style = WIDGETS_OTHER[choice]
        label = tr(key)
    elif source == 7:
        choice = select(sources[7], [tr(k) for k, _p, _s in WIDGETS_TMDB])
        if choice < 0:
            return None
        key, path, style = WIDGETS_TMDB[choice]
        label = tr(key)
    elif source == 9:                       # rows.py fills it with the folder that has the focus in the row above
        path, label = f"masterwork://stacked/{os.urandom(4).hex()}", tr(G("Stacked row", "Gestapelde rij"))
    elif source == 8:
        picked = pick_favourite()
        if not picked:
            return None
        label, path = picked
    elif source == 6:
        picked = pick_playlist()
        if not picked:
            return None
        label, path = picked
    elif source == 4:
        path = keyboard(tr("src_type"), "plugin://")
        if not path:
            return None
        label = path
    else:
        return None
    label = keyboard(tr("rename"), label) or label
    styles = ["poster", "land", "icon"]
    choice = select(tr("style"), [tr(s) for s in styles])
    if choice >= 0:
        style = styles[choice]
    return {"label": label, "path": path, "style": style}


def edit_widgets(menu, tab):
    while True:
        widgets = tab["widgets"]
        labels = [f"{w['label']}" for w in widgets] + [tr("add_widget")]
        label2s = [tr(w["style"]) for w in widgets] + [""]
        choice = select(f"{tab['label']} · {tr('manage_widgets')}", labels, True,
                        ["icons/list.png"] * len(widgets) + ["icons/plus.png"], label2s)
        if choice < 0:
            return
        if choice == len(widgets):
            if len(widgets) >= NWIDGETS:
                xbmcgui.Dialog().ok(HEADING, tr("max_widgets", NWIDGETS))
                continue
            new = pick_widget()
            if new:
                widgets.append(new)
                menu.save()
            continue
        edit_widget(menu, tab, choice)


def edit_widget(menu, tab, choice):
    """The options of one row (also from the rows manager, rowsmgr.py, with the menu key)."""
    widgets = tab["widgets"]
    wd = widgets[choice]
    own = lambda key: tr("own_set") if wd.get(key) else tr("own_none")  # noqa: E731
    options = []                                # (key, text): what the action is, not where it is in the list
    if "action=providers" in wd.get("path", "") or "name=service_row" in wd.get("path", ""):
        options.append(("services", tr("edit_services")))
    options += [("rename", tr("rename")),
                ("change", tr(G("Change to another widget…", "Wijzigen naar een andere widget…"))),
                ("style", f"{tr('style')}: {tr(wd['style'])}"),
                ("sort", f"{tr('sort')}: {sort_name(wd.get('sort', ''))}"),
                ("limit", f"{tr('limit')}: {limit_name(wd.get('limit', ''))}"),
                ("timg", f"{tr('title_img')}: {own('timg')}"),
                ("bg", f"{tr('bg_img')}: {own('bg')}"),
                ("notitle", tr("title_show") if wd.get("notitle") else tr("title_hide")),
                ("folder", f"{tr(G('Open items as folders', 'Items als mappen openen'))}: "
                           f"{tr(G('Yes', 'Ja')) if wd.get('folder') == '1' else (tr(G('No', 'Nee')) if wd.get('folder') == '0' else tr(G('Auto', 'Automatisch')))}"),
                ("place", tr(G("Place: {0} of {1}", "Plaats: {0} van {1}"), choice + 1, len(widgets))),
                ("remove", tr("remove_widget"))]
    pick_act = select(wd["label"], [text for _key, text in options])
    if pick_act < 0:
        return
    act = options[pick_act][0]
    shared = True                               # the same widget on other tabs gets the same change
    if act == "services":
        return
    if act == "rename":
        wd["label"] = keyboard(tr("rename"), wd["label"]) or wd["label"]
    elif act == "change":
        new = pick_widget()
        if not new:
            return
        wd["path"], wd["label"], wd["style"] = new["path"], new["label"], new.get("style") or wd["style"]
        wd["timg"] = ""                         # the title picture belonged to the old widget
        shared = False                          # a new widget: the others with the old address stay as they are
    elif act == "style":
        wd["style"] = {"poster": "land", "land": "icon"}.get(wd["style"], "poster")
    elif act == "sort":
        pick = select(tr("sort"), [name for _key, name in SORTS()])
        if pick < 0:
            return
        wd["sort"] = SORTS()[pick][0]
    elif act == "limit":
        pick = select(tr("limit"), [name for _key, name in LIMITS()])
        if pick < 0:
            return
        wd["limit"] = LIMITS()[pick][0]
        source_page(wd)
    elif act in ("timg", "bg"):
        img = pick_image(tr("title_img") if act == "timg" else tr("bg_img"), wd.get(act, ""))
        if img is None:
            return
        wd[act] = img
    elif act == "notitle":
        wd["notitle"] = "" if wd.get("notitle") else "1"
    elif act == "folder":
        wd["folder"] = {"": "1", "1": "0", "0": ""}.get(wd.get("folder", ""), "")
    elif act == "place":
        places = [tr(G("Place {0}", "Plaats {0}"), n + 1) + (f"  ·  {w['label']}" if n != choice else "  ·  " + tr(G("(here now)", "(nu hier)")))
                  for n, w in enumerate(widgets)]
        to = select(tr(G("Where should '{0}' go?", "Waar moet '{0}' komen?"), wd["label"]), places)
        if to < 0 or to == choice:
            return
        widgets.insert(to, widgets.pop(choice))
        shared = False
    elif act == "remove":
        widgets.pop(choice)
        shared = False
    if shared:
        same = copy_to_same(menu, tab, wd)
        if same:
            notify(tr("same_changed", same))
    menu.save()


SHARED = ("label", "style", "sort", "limit", "timg", "bg", "notitle", "folder")


def copy_to_same(menu, tab, wd):
    """Name, style, sort and pictures of this widget also for the same widget (same address) on the other tabs.
    Returns how many were changed."""
    count = 0
    for other in menu.tabs:
        if other is tab:
            continue
        for w in other["widgets"]:
            if w.get("path") == wd.get("path") and any(w.get(k, "") != wd.get(k, "") for k in SHARED):
                for k in SHARED:
                    w[k] = wd.get(k, "")
                count += 1
    return count


def pick_image(heading, current=""):
    """A picture of your own: a file (also on the network), an address, or none. None = cancelled, '' = none."""
    options = [tr("img_file"), tr("img_url")] + ([tr("img_none")] if current else [])
    choice = select(heading, options)
    if choice == 0:
        path = xbmcgui.Dialog().browseSingle(2, heading, "files", ".png|.jpg|.jpeg|.webp|.gif", True)
        return path or None
    if choice == 1:
        text = keyboard(heading, current)
        return text or None
    if choice == 2:
        return ""
    return None


def SORTS():
    """(Kodi sort method for the Home row, name). Empty = the order of the source."""
    return [("", tr(G("As the source gives it", "Zoals de bron het geeft"))),
            ("title", tr(G("A–Z (title)", "A–Z (titel)"))),
            ("year", tr(G("Year (newest first)", "Jaar (nieuwste eerst)"))),
            ("rating", tr(G("Rating (highest first)", "Beoordeling (hoogste eerst)"))),
            ("dateadded", tr(G("Date added (newest first)", "Datum toegevoegd (nieuwste eerst)"))),
            ("lastplayed", tr(G("Last watched (newest first)", "Laatst bekeken (nieuwste eerst)"))),
            ("playcount", tr(G("Most watched first", "Meest bekeken eerst"))),
            ("random", tr(G("Random", "Willekeurig")))]


def LIMITS():
    """How many titles a Home row shows. Empty = 25 (fast, also on small boxes); 0 = all the source gives."""
    return [("", tr(G("25 (standard)", "25 (standaard)"))), ("50", "50"), ("100", "100"),
            ("0", tr(G("All (can make Home slower)", "Alle (kan Home trager maken)")))]


def source_page(wd):
    """The skin can only show what the source gives. Add-ons decide their own page size; say so."""
    want = {"": 25, "0": 100}.get(wd.get("limit", ""))
    try:
        want = want or int(wd.get("limit"))
    except (TypeError, ValueError):
        return
    path = wd.get("path", "")
    if path.startswith("plugin://") and want > 25:
        notify(tr(G("The add-on decides how many titles it gives per page",
                    "De add-on bepaalt zelf hoeveel titels hij per pagina geeft")))


def limit_name(key):
    for k, name in LIMITS():
        if k == key:
            return name
    return LIMITS()[0][1]


def sort_name(key):
    for k, name in SORTS():
        if k == key:
            return name
    return SORTS()[0][1]


def addon_title(addon_id):
    return xbmc.getInfoLabel(f"System.AddonTitle({addon_id})") or addon_id


def describe_action(action, label=""):
    """A short, readable description of what a tab opens."""
    if action == SHOW_WIDGETS:
        return tr("act_widgets")
    for key, _icon, act in KODI_SCREENS:
        if act == action:
            return tr(key)
    if label:
        return label
    plugin = re.search(r"plugin://([^/?,)]+)", action)
    if plugin:
        return tr(G("Folder in {0}", "Map in {0}"), clean(addon_title(plugin.group(1))))
    run = re.match(r"RunAddon\(([^)]+)\)", action)
    if run:
        return tr(G("Start {0}", "{0} starten"), clean(addon_title(run.group(1))))
    return action if len(action) < 50 else action[:47] + "…"


def pick_action():
    options = [tr("act_widgets"), tr("act_window"), tr("act_folder"), tr("act_addon"), tr("act_fav"), tr("act_type")]
    icons = ["icons/home.png", "icons/view.png", "icons/folder.png", "icons/addons.png",
             "icons/favourites.png", "icons/list.png"]
    choice = select(tr("action"), options, True, icons)
    if choice == 0:
        return SHOW_WIDGETS, None
    while choice == 1:
        groups = ACTION_GROUPS
        group = select(tr("act_window"), [tr(g) for g, _i, _e in groups], True, [i for _g, i, _e in groups])
        if group < 0:
            return None, None
        entries = groups[group][2]
        pick = select(tr(groups[group][0]), [tr(k) for k, _i, _a in entries], True, [i for _k, i, _a in entries])
        if pick >= 0:
            key, icon, action = entries[pick]
            return action, (tr(key).split(" · ")[-1], icon)
    if choice == 2:
        picked = browse(tr("act_folder"))
        if picked:
            return videos(picked[1]), (picked[0], "icons/folder.png")
    if choice == 3:
        addons = video_addons(ALL_ADDONS)
        pick = select(tr("act_addon"), [a[0] for a in addons], True, [a[2] for a in addons])
        if pick >= 0:
            name, addonid, _thumb = addons[pick]
            return f"RunAddon({addonid})", (name, "icons/addons.png")
    if choice == 4:
        favs = jsonrpc("Favourites.GetFavourites", {"properties": ["path", "window", "windowparameter", "thumbnail"]})
        favs = favs.get("favourites") or []
        if not favs:
            xbmcgui.Dialog().ok(HEADING, tr("no_favs"))
            return None, None
        pick = select(tr("act_fav"), [clean(f.get("title")) for f in favs], True, [f.get("thumbnail", "") for f in favs])
        if pick >= 0:
            fav = favs[pick]
            if fav.get("type") == "window":
                action = f"ActivateWindow({fav.get('window')},{fav.get('windowparameter', '')},return)"
            elif fav.get("type") == "media":
                action = f"PlayMedia({fav.get('path')})"
            elif fav.get("type") == "script":
                action = f"RunScript({fav.get('path')})"
            else:
                action = fav.get("path", "")
            return action, (clean(fav.get("title")), "icons/star.png")
    if choice == 5:
        action = keyboard(tr("act_type"), "ActivateWindow(Videos,plugin://,return)")
        if action:
            return action, None
    return None, None


def pick_icon(current):
    labels = [name for name in ICONS] + [tr("icon_own")]
    icons = [f"icons/{name}.png" for name in ICONS] + ["icons/pictures.png"]
    choice = select(tr("tab_icon"), labels, True, icons)
    if choice == len(ICONS):                         # a picture of your own (shown in its own colours)
        img = pick_image(tr("tab_icon"), "" if current.startswith("icons/") else current)
        return img if img else current
    return icons[choice] if choice >= 0 else current


def edit_tab(menu, tab):
    while True:
        start = menu.start_tab() is tab
        actions = [f"{tr('manage_widgets')}  ({len(tab['widgets'])})", f"{tr('rename')}: {tab['label']}",
                   tr("tab_icon"), f"{tr('action')}: {describe_action(tab['action'], tab.get('actionlabel', ''))}", tr("up"), tr("down")]
        if not start:
            actions.append(tr("make_start"))
        actions.append(tr("remove_tab"))
        choice = select(tab["label"], actions)
        if choice < 0:
            return
        index = menu.tabs.index(tab)
        name = actions[choice]
        if choice == 0:
            import rowsmgr                          # 3.1.0: the rows manager (MasterWork_Rows.xml)
            rowsmgr.run(menu, tab)
            continue
        if choice == 1:
            tab["label"] = keyboard(tr("rename"), tab["label"]) or tab["label"]
        elif choice == 2:
            tab["icon"] = pick_icon(tab["icon"])
        elif choice == 3:
            action, suggest = pick_action()
            if not action:
                continue
            tab["action"] = action
            tab["actionlabel"] = suggest[0] if suggest else ""
        elif choice == 4 and index > 0:
            menu.tabs[index - 1], menu.tabs[index] = tab, menu.tabs[index - 1]
        elif choice == 5 and index < len(menu.tabs) - 1:
            menu.tabs[index + 1], menu.tabs[index] = tab, menu.tabs[index + 1]
        elif name == tr("make_start"):
            menu.start = tab
        elif name == tr("remove_tab"):
            if xbmcgui.Dialog().yesno(HEADING, tr("remove_tab_q", tab["label"])):
                menu.tabs.remove(tab)
                menu.save()
                return
            continue
        else:
            continue
        menu.save()


def add_tab(menu):
    if len(menu.tabs) >= NTABS:
        xbmcgui.Dialog().ok(HEADING, tr("max_tabs", NTABS))
        return
    action, suggest = pick_action()
    if not action:
        return
    label, icon = suggest or (tr("new_tab"), "icons/star.png")
    label = keyboard(tr("rename"), label) or label
    tab = {"label": label, "icon": icon, "action": action, "actionlabel": suggest[0] if suggest else "",
           "widgets": [], "slot": 0}
    menu.tabs.append(tab)
    menu.save()
    edit_tab(menu, tab)


def editor():
    menu = Menu()
    if not menu.tabs:
        menu.set_defaults()
        menu.save()
    while True:
        start = menu.start_tab()
        labels, label2s, icons = [], [], []
        for tab in menu.tabs:
            labels.append(tab["label"] + (f"  ·  {tr('start')}" if tab is start else ""))
            n = len(tab["widgets"])
            label2s.append(f"{describe_action(tab['action'], tab.get('actionlabel', ''))}  ·  " + (tr("widgets_n", n) if n else tr("no_widgets")))
            icons.append(tab["icon"])
        labels += [tr("add_tab"), tr("reset")]
        label2s += ["", ""]
        icons += ["icons/plus.png", "icons/refresh.png"]
        choice = select(tr("menu"), labels, True, icons, label2s)
        if choice < 0:
            break
        if choice < len(menu.tabs):
            edit_tab(menu, menu.tabs[choice])
        elif choice == len(menu.tabs):
            add_tab(menu)
        elif xbmcgui.Dialog().yesno(HEADING, tr("reset_q")):
            menu.set_defaults()
            menu.save()
            abukarim_power()
    notify(tr("saved"))


def add_here():
    """Context menu "Add to Home as widget" (from the video add-on): the folder under the cursor becomes a widget on a tab you pick.
    The folder comes in Window(home).Property(masterwork.addw.path / .label)."""
    home = xbmcgui.Window(10000)
    path, label = home.getProperty("masterwork.addw.path"), clean(home.getProperty("masterwork.addw.label"))
    home.clearProperty("masterwork.addw.path")
    home.clearProperty("masterwork.addw.label")
    if not path:
        return
    menu = Menu()
    if not menu.tabs:
        menu.set_defaults()
    tabs = [t for t in menu.tabs if t["action"] == SHOW_WIDGETS or t["widgets"]]
    labels = [t["label"] for t in tabs] + [tr("add_tab").lstrip("+ ").strip()]
    label2s = [tr("widgets_n", len(t["widgets"])) if t["widgets"] else tr(G("no widgets yet", "nog geen widgets")) for t in tabs] + [""]
    icons = [t["icon"] for t in tabs] + ["icons/plus.png"]
    choice = select(tr(G("Add \"{0}\" to which tab?", "\"{0}\" toevoegen aan welke tab?"), label or path), labels, True, icons, label2s)
    if choice < 0:
        return
    if choice == len(tabs):
        if len(menu.tabs) >= NTABS:
            xbmcgui.Dialog().ok(HEADING, tr("max_tabs", NTABS))
            return
        name = keyboard(tr("rename"), label or tr("new_tab")) or label or tr("new_tab")
        tab = {"label": name, "icon": "icons/star.png", "action": SHOW_WIDGETS, "actionlabel": "", "widgets": [], "slot": 0}
        start = menu.start_tab()
        at = menu.tabs.index(start) + 1 if start in menu.tabs else len(menu.tabs)
        menu.tabs.insert(at, tab)                    # right after the start tab
        menu.start = start
    else:
        tab = tabs[choice]
    if len(tab["widgets"]) >= NWIDGETS:
        xbmcgui.Dialog().ok(HEADING, tr("max_widgets", NWIDGETS))
        return
    name = keyboard(tr("rename"), label or path) or label or path
    styles = ["poster", "land", "icon"]
    style = select(tr("style"), [tr(s) for s in styles])
    tab["widgets"].append({"label": name, "path": path, "style": styles[style] if style > 0 else "poster"})
    menu.save()
    notify(tr(G("Widget added to {0}", "Widget toegevoegd aan {0}"), tab["label"]))


def init():
    menu = Menu()
    if not menu.tabs:
        menu.set_defaults()
        abukarim_power()
        pass  # calendar tab removed with agenda deletion
    menu.save()
    # select the start tab now that it is known (Home asked for this before the menu existed)
    pos = get("masterwork.homepos")
    if pos and xbmc.getCondVisibility("Window.IsActive(home)"):
        import homefocus
        homefocus.select_start()
        if xbmc.getCondVisibility("Control.IsVisible(9991)"):        # only when the start tab has rows already
            xbmc.executebuiltin("SetFocus(9100)")


def ensure_rows():
    """0.78.8, at every start: the default widgets without 'Restore the default menu'.

    The menu is written once; when that went wrong (tabs without one row), or when it was written before TMDb Helper was
    there (rows of the Kodi library, and that library is empty), Home stayed without widgets until you restored the
    default menu by hand. A menu with any row you chose yourself, or that you emptied yourself, is never touched."""
    if not _has_tmdb():
        return
    menu = Menu()
    rows = own_rows(menu.tabs)
    library = library_tabs(True)[0]
    if rows:
        standard = {w["path"] for tab in library for w in tab["widgets"]}
        if any(w["path"] not in standard for w in rows) \
                or xbmc.getCondVisibility("Library.HasContent(movies) | Library.HasContent(tvshows)"):
            return
    elif get("masterwork.menu.norows"):
        return
    found = abukarim_tabs()
    if not found:
        return
    tabs, start = found
    known = {tab["action"] for tab in tabs + library}
    mine = [tab for tab in menu.tabs if tab["action"] not in known]         # tabs you made yourself stay, at the end
    menu.tabs = (tabs + mine)[:NTABS] if len(tabs) + len(mine) <= NTABS else tabs[:NTABS - len(mine)] + mine
    menu.start = tabs[start - 1]
    menu.save()
    abukarim_power()
    xbmc.log(f"[skin.master.work] menu: default widgets restored by itself ({len(own_rows(menu.tabs))} rows)", xbmc.LOGINFO)


# MDBList lists that no longer exist: TMDb Helper gives an error for them at every start
DEAD_LISTS = ("136092", "150970")


def dead_lists_once():
    """0.75.9, once: take the rows of lists that are gone out of the menu on the box."""
    if get("masterwork.deadlists"):
        return
    menu = Menu()
    if not menu.tabs:
        return
    gone = 0
    for tab in menu.tabs:
        keep = [w for w in tab["widgets"] if not any(f"list_id={i}&" in w["path"] + "&" for i in DEAD_LISTS)]
        gone += len(tab["widgets"]) - len(keep)
        tab["widgets"] = keep
    if gone:
        menu.save()
        xbmc.log(f"[skin.master.work] menu: {gone} rows of lists that are gone removed", xbmc.LOGINFO)
    put("masterwork.deadlists", "1")


def ablive_once():
    """0.75.3, once: the AB Live tab for a menu that was made before it (only when the add-on is installed)."""
    if get("masterwork.ablivetab") or not xbmc.getCondVisibility("System.HasAddon(plugin.video.ablive)"):
        return
    menu = Menu()
    if not menu.tabs:
        return
    if not any("plugin.video.ablive" in tab["action"] for tab in menu.tabs):
        new = next((t for t in abukarim_menu().get("tabs") or [] if t.get("needs") == "plugin.video.ablive"), None)
        if not new or len(menu.tabs) >= NTABS:
            return                                          # no place yet: tried again at the next start
        at = next((n for n, tab in enumerate(menu.tabs) if "plugin.video.youtube" in tab["action"] or "AddonBrowser" in tab["action"]),
                  len(menu.tabs))
        menu.tabs.insert(at, {"label": new["label"], "icon": new["icon"], "action": new["action"], "widgets": [], "slot": 0})
        menu.save()
    put("masterwork.ablivetab", "1")


def addons_once():
    """One time for existing menus: give an Add-ons item without rows its add-on rows."""
    if get("masterwork.addonw4"):
        return
    put("masterwork.addonw4", "1")
    menu = Menu()
    changed = False
    for tab in menu.tabs:
        is_addons = "AddonBrowser" in tab["action"] or "addons" in tab.get("icon", "").lower() \
            or tab["label"].strip().lower() in ("add-ons", "addons")
        mine = all(w["path"].startswith(("addons://", "favourites://")) for w in tab["widgets"])
        if is_addons and mine:
            tab["widgets"] = addon_widgets()
            changed = True
    if changed:
        menu.save()
        xbmc.executebuiltin("Container.Refresh")


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "init":
        init()
    elif arg == "addons":
        addons_once()
    elif arg == "addwidget":
        add_here()
    elif arg == "reset":
        if xbmcgui.Dialog().yesno(HEADING, tr("reset_q")):
            m = Menu()
            m.set_defaults()
            m.save()
            abukarim_power()
    else:
        editor()
