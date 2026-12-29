"""Plex-style option menu of a title: its poster and logo on its own blurred artwork, the options beside them."""
import threading

import xbmc
import xbmcaddon
import xbmcgui

from resources.lib import artwork, ops, plex, sets, warm, widgets
from resources.lib import strings as S
from resources.lib.actions import log

ADDON = xbmcaddon.Addon('script.plexux.helper')
L_OPTIONS = 100
HOME = xbmcgui.Window(10000)
# Font Awesome, from the skin's icon font
PLAY, RESTART, SHUFFLE, FILM, STAR = '\uf04b', '\uf2ea', '\uf074', '\uf008', '\uf005'
CHECK, CHECK_ALL, UNCHECK, REMOVE = '\uf00c', '\uf560', '\uf070', '\uf056'
SHOW, EPISODES, COLLECTION = '\uf26c', '\uf03a', '\uf5fd'


def show_pictures(art):
    """Poster, logo and blurred artwork for the page. On the Home window: $INFO[Window.Property()] of a dialog that
    closes is empty at once, the pictures would vanish before the page has faded out."""
    art = art or {}

    def first(*names):
        return next((ops.plain_url(art[n]) for n in names if art.get(n)), '')
    logo = first('clearlogo', 'tvshow.clearlogo')
    for name, value in (('poster', first('season.poster', 'tvshow.poster', 'poster')),
                        ('logo', artwork.ready(artwork.LOGO, logo) or logo),
                        ('blur', artwork.ready(artwork.BLUR, first('fanart', 'tvshow.fanart')))):
        HOME.setProperty('plexux_m_' + name, value)


class Menu(xbmcgui.WindowXMLDialog):
    def __init__(self, *args, **kwargs):
        self.title, self.subtitle = kwargs['title'], kwargs['subtitle']
        self.options, self.rating_key = kwargs['options'], kwargs.get('rating_key')
        self.selected = kwargs.get('selected', 0)
        self.colors = kwargs.get('colors') or warm.colours(self.rating_key)
        self.choice = -1
        show_pictures(kwargs.get('art'))

    def onInit(self):
        self.setProperty('title', self.title)
        self.setProperty('subtitle', self.subtitle)
        self.apply_colors(self.colors or {'topLeft': '1d2b6e', 'topRight': '3b3fb0', 'bottomLeft': '6a4a9a'})
        if not self.colors and self.rating_key:
            threading.Thread(target=self._fetch_colors, daemon=True).start()
        self.fill(self.getControl(L_OPTIONS))
        self.setFocusId(L_OPTIONS)

    def fill(self, control):
        items = []
        for label, glyph in self.options:
            li = xbmcgui.ListItem(label, offscreen=True)
            li.setProperty('glyph', glyph)
            items.append(li)
        control.addItems(items)

    def _fetch_colors(self):
        colors = plex.metadata(self.rating_key).get('UltraBlurColors')
        if colors:
            self.apply_colors(colors)

    def apply_colors(self, c):
        # full ARGB on the Home window: $INFO[Window.Property()] in colordiffuse resolves against the
        # topmost window, so any dialog on top would blank the colours (grey flash)
        home = xbmcgui.Window(10000)
        home.setProperty('plexux_m_c_tl', 'FF' + c.get('topLeft', '000000'))
        home.setProperty('plexux_m_c_tr', 'FF' + c.get('topRight', '000000'))
        home.setProperty('plexux_m_c_bl', 'B3' + c.get('bottomLeft', '000000'))

    def onClick(self, control_id):
        if control_id == L_OPTIONS:
            self.choice = self.getControl(L_OPTIONS).getSelectedPosition()
            self.close()


def show(title, subtitle, options, colors=None, rating_key=None, art=None):
    """options: [(label, icon)]. Returns the chosen index or -1."""
    win = Menu('script-plexux-menu.xml', ADDON.getAddonInfo('path'), 'default', '1080i',
               title=title, subtitle=subtitle, options=options, colors=colors, rating_key=rating_key, art=art)
    win.doModal()
    choice = win.choice
    del win
    return choice


class Rate(xbmcgui.WindowXMLDialog):
    """Plex-style star rating in half-star steps: left/right changes, OK saves, 'Remove rating' clears."""
    def __init__(self, *args, **kwargs):
        self.title, self.rating = kwargs['title'], int(kwargs.get('current') or 0)
        self.colors, self.rating_key = kwargs.get('colors'), kwargs.get('rating_key')
        self.result = None
        show_pictures(kwargs.get('art'))

    def onInit(self):
        self.setProperty('title', self.title)
        self.setProperty('subtitle', S.get(S.RATE))
        self.setProperty('remove_label', S.get(S.REMOVE_RATING))
        Menu.apply_colors(self, self.colors or {'topLeft': '1d2b6e', 'topRight': '3b3fb0', 'bottomLeft': '6a4a9a'})
        if not self.colors and self.rating_key:
            threading.Thread(target=Menu._fetch_colors, args=(self,), daemon=True).start()
        self.show_rating()
        self.setFocusId(201)

    def show_rating(self):
        self.setProperty('rating', str(self.rating))
        self.setProperty('rating_text', f'{self.rating / 2:g}/5' if self.rating else '')

    def onAction(self, action):
        aid = action.getId()
        if self.getFocusId() == 201 and aid in (xbmcgui.ACTION_MOVE_LEFT, xbmcgui.ACTION_MOVE_RIGHT):
            step = 1 if aid == xbmcgui.ACTION_MOVE_RIGHT else -1
            self.rating = max(1, min(10, self.rating + step))
            self.show_rating()
        elif aid in (xbmcgui.ACTION_NAV_BACK, xbmcgui.ACTION_PREVIOUS_MENU):
            self.close()

    def onClick(self, control_id):
        if control_id == 201 and self.rating:
            self.result = self.rating
        elif control_id == 210:
            self.result = 0
        else:
            return
        self.close()


def rate(title, current=0, colors=None, rating_key=None, art=None):
    """Returns the new rating 0-10 (0 = removed) or None if cancelled."""
    win = Rate('script-plexux-rate.xml', ADDON.getAddonInfo('path'), 'default', '1080i',
               title=title, current=current, colors=colors, rating_key=rating_key, art=art)
    win.doModal()
    result = win.result
    del win
    return result


def open_collection(rating_key, collection):
    from resources.lib import details, library
    library.open_collection(plex.metadata(rating_key)['librarySectionID'], collection,
                            details.hub_properties(xbmcgui.getCurrentWindowId()))


# ---------------------------------------------------------------- Plex '…' menu for library items
def item_menu(kind, dbid, colors=None, navigate=None, on_change=None, play=None, open_page=None):
    """Plex '…' menu for a Kodi library item. Returns True if something changed.
    open_page: how the page underneath opens a detail page. A video always starts from one: it brings the waiting
    screen, and whatever lies below (library, search, collection) makes room for the video.
    navigate, play: the '…' menu of a detail page itself."""
    from resources.lib import details
    in_details = navigate is not None
    open_page = open_page or details.open_details
    navigate = navigate or open_page
    play = play or (lambda what, wanted, resume: open_page(what, wanted, start=resume))

    def play_one(tvshowid, season=None, episodeid=None):
        episodeid = episodeid or ops.random_episode(tvshowid, season)
        if episodeid:
            play('episode', episodeid, False)
    props = {'episode': ['title', 'showtitle', 'season', 'episode', 'playcount', 'resume', 'file', 'tvshowid', 'userrating', 'art'],
             'movie': ['title', 'runtime', 'playcount', 'resume', 'file', 'trailer', 'year', 'userrating', 'art'],
             'tvshow': ['title', 'episode', 'watchedepisodes', 'file', 'userrating', 'art'],
             'season': ['title', 'showtitle', 'season', 'tvshowid', 'episode', 'watchedepisodes', 'art']}.get(kind)
    if not props:
        return False
    it = ops.get(kind, dbid, props)
    entries = []

    def add(label, glyph, fn):
        entries.append((label, glyph, fn))
    resumable = bool((it.get('resume') or {}).get('position'))
    rating_key = plex.plex_id(it.get('file'))

    def add_remove():
        if widgets.in_continue(rating_key):
            add(S.get(S.REMOVE_CONTINUE), REMOVE, lambda: ops.remove_from_continue(rating_key))

    if kind == 'episode':
        title, subtitle = it.get('showtitle', ''), f"S{it['season']} E{it['episode']}  ·  {it.get('title', '')}"
        add(S.get(S.RESUME if resumable else S.PLAY), PLAY, lambda: play('episode', dbid, True))
        if resumable:
            add(S.get(S.RESTART), RESTART, lambda: play('episode', dbid, False))
        add_remove()
        add(S.get(S.UNWATCHED_MARK if it.get('playcount') else S.WATCHED_MARK), UNCHECK if it.get('playcount') else CHECK,
            lambda: ops.set_watched('episode', dbid, not it.get('playcount')))
        add(S.get(S.GO_SHOW), SHOW, lambda: navigate('tvshow', it['tvshowid']))
        if not in_details:
            add(S.get(S.GO_SEASON), EPISODES, lambda: open_page('episode', dbid))
        add(S.get(S.SHUFFLE_SEASON), SHUFFLE, lambda: play_one(it['tvshowid'], it['season']))
        add(S.get(S.SEASON_WATCHED), CHECK_ALL, lambda: ops.set_show_watched(it['tvshowid'], True, it['season']))
        add(S.get(S.RATE), STAR, lambda: ops.rate('episode', dbid, it.get('file'), it.get('showtitle', ''), it.get('userrating'), colors))
    elif kind == 'movie':
        title = it.get('title', '')
        subtitle = '  ·  '.join(p for p in (str(it.get('year') or ''), details.fmt_duration(it.get('runtime'))) if p)
        add(S.get(S.RESUME if resumable else S.PLAY), PLAY, lambda: play('movie', dbid, True))
        if resumable:
            add(S.get(S.RESTART), RESTART, lambda: play('movie', dbid, False))
        add_remove()
        if it.get('trailer'):
            add(S.get(S.PLAY_TRAILER), FILM, lambda: xbmc.executebuiltin(f"PlayMedia({it['trailer']})"))
        add(S.get(S.UNWATCHED_MARK if it.get('playcount') else S.WATCHED_MARK), UNCHECK if it.get('playcount') else CHECK,
            lambda: ops.set_watched('movie', dbid, not it.get('playcount')))
        for c in sets.of_movie(plex.metadata(rating_key))[:2] if rating_key else []:
            add(S.get(S.COLLECTION, c['title']), COLLECTION, lambda c=c: open_collection(rating_key, c))
        add(S.get(S.RATE), STAR, lambda: ops.rate('movie', dbid, it.get('file'), it.get('title', ''), it.get('userrating'), colors))
    elif kind == 'tvshow':
        watched = it.get('episode') and it.get('watchedepisodes') == it.get('episode')
        title, subtitle = it.get('title', ''), ''
        add(S.get(S.PLAY), PLAY, lambda: (lambda e: e and play('episode', e['episodeid'], True))(ops.next_episode(dbid)))
        add(S.get(S.SHUFFLE), SHUFFLE, lambda: play_one(dbid))
        add(S.get(S.SHOW_UNWATCHED if watched else S.SHOW_WATCHED), UNCHECK if watched else CHECK_ALL,
            lambda: ops.set_show_watched(dbid, not watched))
        add(S.get(S.RATE), STAR, lambda: ops.rate('tvshow', dbid, it.get('file'), it.get('title', ''), it.get('userrating'), colors))
    else:  # season
        watched = it.get('episode') and it.get('watchedepisodes') == it.get('episode')
        title, subtitle = it.get('showtitle', ''), S.season_label(it.get('season'))
        add(S.get(S.SHUFFLE_SEASON), SHUFFLE, lambda: play_one(it['tvshowid'], it['season']))
        add(S.get(S.SEASON_UNWATCHED if watched else S.SEASON_WATCHED), UNCHECK if watched else CHECK_ALL,
            lambda: ops.set_show_watched(it['tvshowid'], not watched, it['season']))
        add(S.get(S.GO_SHOW), SHOW, lambda: navigate('tvshow', it['tvshowid']))

    choice = show(title, subtitle, [e[:2] for e in entries], colors=colors, rating_key=rating_key, art=it.get('art'))
    if choice < 0:
        return False
    log(f'menu {kind} {dbid}: {entries[choice][0]}')
    entries[choice][2]()
    if on_change:
        on_change()
    return True
