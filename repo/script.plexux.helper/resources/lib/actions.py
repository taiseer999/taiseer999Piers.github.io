"""Plex-like select behaviour for Kodi (Arctic Fuse 3 + PlexKodiConnect).

The keymap sends NotifyAll(plexux,select) instead of Select in Home, the
AF3 hub windows and the Videos window. `on_select` decides what Plex would do
(open the Plex-style detail page, or resume an episode from a season list)
and falls back to Kodi's normal Select action for everything else.
"""
import contextlib
import json
import threading

import xbmc
import xbmcgui

WINDOW_HOME = 10000
WINDOW_VIDEOS = 10025
WINDOW_SCRIPT = 13000      # the first of the windows scripts open
# AF3 hub windows 1101-1104 and 1106-1109 (custom window ids are offset by WINDOW_HOME)
WIDGET_WINDOWS = {WINDOW_HOME} | {i + o for i in (*range(1101, 1105), *range(1106, 1110)) for o in (0, WINDOW_HOME)}
# AF3 search window: its results are library items too, shown with the same info/logo as a hub
SEARCH_WINDOWS = {1105, 1105 + WINDOW_HOME}
WIDGET_WINDOWS |= SEARCH_WINDOWS


def log(msg, level=xbmc.LOGINFO):
    xbmc.log(f'[plexux] {msg}', level)


def jsonrpc(method, **params):
    req = {'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params}
    return json.loads(xbmc.executeJSONRPC(json.dumps(req))).get('result') or {}


def info(label):
    return xbmc.getInfoLabel(label)


PAGES = 'plexux_pages'            # Home property: PlexUX pages that exist right now
RELOAD_SKIN = 'plexux_reload_skin'  # Home property: a skin reload waits until they are gone
_pages_lock = threading.Lock()


@contextlib.contextmanager
def page_open():
    """A PlexUX page exists - shown, or hidden behind a video it comes back over. A skin reload destroys its
    controls under it and the page's next call into one crashed Kodi (PKC reloads the skin after a stop between
    60 s and 3 min, addonpatch 'pkc-plexux-reload-skin'). Reloads wait while this is set (counted: the service
    and RunScript can each hold pages)."""
    home = xbmcgui.Window(WINDOW_HOME)
    with _pages_lock:
        home.setProperty(PAGES, str(int(home.getProperty(PAGES) or 0) + 1))
    try:
        yield
    finally:
        with _pages_lock:
            left = int(home.getProperty(PAGES) or 1) - 1
            if left > 0:
                home.setProperty(PAGES, str(left))
            else:
                home.clearProperty(PAGES)


def default_select():
    xbmc.executebuiltin('Action(Select)')


def focused_dbitem():
    """(dbtype, dbid) of the focused list item, or (None, None)."""
    dbtype, dbid = info('ListItem.DBTYPE'), info('ListItem.DBID')
    if not dbtype or not dbid.isdigit() or int(dbid) <= 0:
        return None, None
    return dbtype, int(dbid)


def play_episode(episodeid):
    log(f'resume episode {episodeid}')
    jsonrpc('Player.Open', item={'episodeid': episodeid}, options={'resume': True})


def open_details(dbtype, dbid, art='', start=None):
    """art: the blurred background the hub shows for this title (artwork.py), if it shows its own."""
    from resources.lib import details  # lazy: keeps the keymap path fast for plain Select
    details.open_details(dbtype, dbid, hub_logo=(*hub_logo(), art), start=start)


def hub_logo():
    """The cropped clearlogo Arctic Fuse (TMDb Helper) shows for the focused item right now, and what it was made of."""
    home = xbmcgui.Window(10000)
    return (home.getProperty('TMDbHelper.ListItem.Current.CropImage'),
            home.getProperty('TMDbHelper.ListItem.Current.CropImage.Original'))


def plex_folder_state():
    """Plex hubs group several new episodes into a season (or show) entry; PlexKodiConnect lists those as
    plugin folders without a Kodi id. Map them to our page: season -> its episodes, show -> the show page."""
    import re
    from resources.lib import plex
    path = info('ListItem.FolderPath') or info('ListItem.FileNameAndPath')
    m = re.search(r'plexkodiconnect/\?mode=browseplex&key=%2Flibrary%2Fmetadata%2F(\d+)', path)
    if not m:
        return None
    md = plex.metadata(m.group(1))
    if md.get('type') == 'season':
        show_rk, season = md.get('parentRatingKey'), md.get('index')
    elif md.get('type') == 'show':
        show_rk, season = md.get('ratingKey'), None
    else:
        return None
    shows = jsonrpc('VideoLibrary.GetTVShows', properties=['file'],
                    filter={'field': 'path', 'operator': 'contains', 'value': f'.tvshows/{show_rk}/'}).get('tvshows')
    if not shows:
        return None
    tvshowid = shows[0]['tvshowid']
    if season is None:
        return {'page': 'show', 'tvshowid': tvshowid}
    return {'page': 'episodes', 'tvshowid': tvshowid, 'season': int(season), 'episodeid': None}


def on_menu():
    """Long OK: Plex '…' menu for library items, Kodi's context menu for everything else."""
    if WINDOW_SCRIPT <= xbmcgui.getCurrentWindowDialogId() < WINDOW_SCRIPT + 100:
        # a page of ours, or another add-on's window. The library's posters are a list of Kodi's, which answers
        # ContextMenu with its own menu before the page hears of it: it gets a key that no list knows
        xbmc.executebuiltin('Action(Red)' if info('Window.Property(own_menu)') else 'Action(ContextMenu)')
        return
    window = xbmcgui.getCurrentWindowId()
    dbtype, dbid = focused_dbitem()
    if (xbmc.getCondVisibility('System.AddonIsEnabled(plugin.video.plexkodiconnect)')
            and (window in WIDGET_WINDOWS or window == WINDOW_VIDEOS)) and dbtype in ('episode', 'movie', 'tvshow', 'season'):
        from resources.lib import menu
        art = info('ListItem.Art(plexux_blur)')
        return menu.item_menu(dbtype, dbid, open_page=lambda kind, wanted, start=None: open_details(
            kind, wanted, art if (kind, wanted) == (dbtype, dbid) else '', start))
    xbmc.executebuiltin('Action(ContextMenu)')


def on_search_select():
    """OK on a result of Arctic Fuse's search (SkinVariables multisearch, addonpatch 'skinvariables-multisearch-
    plexux'): the focused library title opens our page. Its logo sits elsewhere than on a hub, so no logo morph."""
    dbtype, dbid = focused_dbitem()
    if dbtype not in ('episode', 'movie', 'tvshow', 'season'):
        # no Action(Select) here: the search would answer it with this same message again
        return log(f'search result without a library id ({dbtype}, {dbid}): nothing opened', xbmc.LOGWARNING)
    from resources.lib import details
    details.open_details(dbtype, dbid)


def on_select():
    window = xbmcgui.getCurrentWindowId()
    # one question instead of three: Kodi answers each with the next frame (42 ms at 24 Hz)
    item = jsonrpc('XBMC.GetInfoLabels', labels=['ListItem.DBTYPE', 'ListItem.DBID', 'ListItem.Art(plexux_blur)',
                                                    'ListItem.Property(plexux_hint)'])
    if item.get('ListItem.Property(plexux_hint)'):          # "still being read": nothing to open
        return
    dbtype, dbid = item.get('ListItem.DBTYPE'), item.get('ListItem.DBID') or ''
    dbtype, dbid = (dbtype, int(dbid)) if dbtype and dbid.isdigit() and int(dbid) > 0 else (None, None)
    if not xbmc.getCondVisibility('System.AddonIsEnabled(plugin.video.plexkodiconnect)'):
        return default_select()             # no Plex behind the titles: Kodi's own way
    if window in WIDGET_WINDOWS and dbtype in ('episode', 'movie', 'tvshow', 'season'):
        return open_details(dbtype, dbid, item.get('ListItem.Art(plexux_blur)', ''))
    is_folder = xbmc.getCondVisibility('ListItem.IsFolder')
    if window in WIDGET_WINDOWS and is_folder:
        state = plex_folder_state()
        if state:
            from resources.lib import details
            log(f'plex folder -> {state}')
            return details.open_state(state, hub_logo=(*hub_logo(), item.get('ListItem.Art(plexux_blur)', '')))
    if window == WINDOW_VIDEOS:
        if dbtype == 'episode' and not is_folder:
            return play_episode(dbid)
        if dbtype in ('movie', 'tvshow', 'season'):
            return open_details(dbtype, dbid)
    return default_select()
