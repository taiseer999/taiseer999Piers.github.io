"""Plex-style detail pages (movie, show, season/episodes) as one Kodi window."""
import functools
import threading
import time

import xbmc
import xbmcaddon
import xbmcgui

from resources.lib import artwork, menu, ops, player, plex, sets, store, versions, warm
from resources.lib import strings as S
from resources.lib.actions import log, page_open
from resources.lib.ops import plain_url

ADDON = xbmcaddon.Addon('script.plexux.helper')
XML = 'script-plexux-details.xml'
HOME = xbmcgui.Window(10000)
PREFIX = 'plexux_d_'

L_DATA, L_SEASONS, L_EPISODES, L_SHOW_SEASONS, L_BUTTONS, L_CAST = 90, 100, 200, 250, 300, 400
DEFAULT_COLORS = {'topLeft': '1d1846', 'topRight': '3a2a8c', 'bottomLeft': '4a2a6a', 'bottomRight': '2a2250'}

GLYPH_PLAY, GLYPH_RESTART, GLYPH_CHECK, GLYPH_CHECKED = '', '', '', ''
GLYPH_STAR, GLYPH_FILM, GLYPH_MORE, GLYPH_SHUFFLE = '', '', '', ''

EP_PROPS = ['title', 'episode', 'season', 'plot', 'firstaired', 'runtime', 'rating', 'ratings', 'userrating',
            'playcount', 'resume', 'art', 'file', 'streamdetails', 'director', 'showtitle', 'tvshowid']
MOVIE_PROPS = ['title', 'year', 'runtime', 'mpaa', 'genre', 'plot', 'director', 'rating', 'ratings', 'userrating',
               'playcount', 'resume', 'art', 'file', 'streamdetails', 'cast', 'trailer', 'premiered', 'setid', 'set']
L_COLLECTION, L_SIMILAR = 450, 460
L_WAIT_FANART, L_WAIT_LOGO = 960, 961   # waiting / closing screen images, set with fixed paths in play()
PICTURES = 0.8         # Kodi loads the page's pictures again after a video
CLOSE_FADE = 0.35       # the closing screen fades in over the video this long after Stop (WindowOpen in the skin file)
START_AFTER = 0.1       # Play: PlexKodiConnect needs 0.25 s before Kodi has anything to do, the waiting screen fades in meanwhile
SHOW_PROPS = ['title', 'year', 'mpaa', 'genre', 'plot', 'rating', 'ratings', 'userrating', 'episode',
              'watchedepisodes', 'art', 'cast', 'file', 'season']


# ---------------------------------------------------------------- formatting helpers
def fmt_duration(seconds):
    minutes = int(round((seconds or 0) / 60))
    if minutes <= 0:
        return ''
    return f'{minutes // 60} h {minutes % 60} m' if minutes >= 60 else f'{minutes} m'


def remaining(resume):
    pos, total = (resume or {}).get('position', 0), (resume or {}).get('total', 0)
    if not (pos > 0 and total > pos):
        return ''
    left = fmt_duration(total - pos)
    return S.get(S.LEFT, left.replace(' m', ' min') if total - pos < 3600 else left)


def query_seasons(tvshowid):
    return [dict(s, label=S.season_label(s['season'])) for s in ops.seasons(tvshowid)]


def query_episodes(tvshowid, season):
    return ops.episodes(tvshowid, season, EP_PROPS)


class Prefetch:
    """The library queries of a show page's first render (seasons, the next episode / the season's episodes),
    started at the click in parallel while Kodi loads the window - one after the other in onInit they made a
    show page take ~650 ms to appear. Each result is used once; anything missing is queried as before."""

    def __init__(self, state):
        self.tvshowid = state.get('tvshowid')
        self.results, self.done = {}, {}
        if self.tvshowid is None:
            return
        tv = self.tvshowid
        queries = [('seasons', lambda: query_seasons(tv))]
        if state.get('page') == 'show':
            queries.append(('next', lambda: ops.next_episode(tv)))
        elif state.get('season') is not None:
            season = state['season']
            queries.append((('episodes', season), lambda: query_episodes(tv, season)))
        jobs = [(key, query, threading.Event()) for key, query in queries]
        self.done = {key: done for key, _, done in jobs}
        threading.Thread(target=self._run, args=(jobs,), daemon=True).start()

    def _run(self, jobs):
        # one after the other: they take milliseconds each, side by side they only fight for Python's lock
        for key, query, done in jobs:      # `take` removes the event from self.done while it waits for it
            try:
                self.results[key] = query()
            except Exception as exc:
                log(f'prefetch {key} failed: {exc!r}', xbmc.LOGWARNING)
            done.set()

    def take(self, key, tvshowid):
        """The prefetched result, or None (not prefetched, other show, failed)."""
        done = self.done.pop(key, None)
        if done is None or tvshowid != self.tvshowid:
            return None
        done.wait(3.0)
        return self.results.pop(key, None)


NO_PREFETCH = Prefetch({})


# ---------------------------------------------------------------- Plex colours of the focused hub item
_focused = {'key': None, 'since': 0.0, 'busy': False, 'fetched': None, 'at': 0.0}
COLOR_DWELL = 0.4        # s on one item before its colours are fetched (no request per item while scrolling)


def colors_prefetch_tick():
    """Service loop: Plex's UltraBlur colours of the title focused on a hub, fetched while the user looks at it.
    The first opening of a title showed the page dark (Arctic Fuse's overlay) and only ~0.3 s later in its
    colour, when the colours came from the server; now they are in plex' metadata cache before OK."""
    from resources.lib import actions
    # nobody presses a key and this title is done: every label below waits for a frame, four times a second all night
    if _focused['key'] and _focused['fetched'] == _focused['key'] and xbmc.getGlobalIdleTime() >= 2:
        return
    if xbmcgui.getCurrentWindowId() not in actions.WIDGET_WINDOWS or HOME.getProperty(actions.PAGES):
        return
    dbtype, dbid = xbmc.getInfoLabel('ListItem.DBTYPE'), xbmc.getInfoLabel('ListItem.DBID')
    if dbtype not in ('movie', 'tvshow', 'season', 'episode') or not dbid.isdigit():
        return
    key, now = (dbtype, int(dbid)), time.monotonic()
    if key != _focused['key']:
        _focused.update(key=key, since=now)
        return
    fresh = _focused['fetched'] == key and now - _focused['at'] < plex.METADATA_TTL - 10
    if _focused['busy'] or fresh or now - _focused['since'] < COLOR_DWELL:
        return
    _focused['busy'] = True
    threading.Thread(target=_fetch_colors, args=(key,), daemon=True).start()


def _fetch_colors(key):
    dbtype, dbid = key
    try:
        if dbtype in ('episode', 'season'):     # the page shows the show's colours
            dbid = ops.get(dbtype, dbid, ['tvshowid']).get('tvshowid')
        kind = 'movie' if dbtype == 'movie' else 'tvshow'
        rk = plex.plex_id(ops.get(kind, dbid, ['file']).get('file')) if dbid else None
        if rk:
            plex.metadata(rk)
    except Exception as exc:
        log(f'colour prefetch {key} failed: {exc!r}', xbmc.LOGWARNING)
    finally:
        _focused.update(busy=False, fetched=key, at=time.monotonic())


def blur_for(url):
    """Arctic Fuse's blurred artwork for this fanart (see artwork.py), if it exists."""
    if not url:
        return ''
    from resources.lib.library import blur_path
    return blur_path(url)


def ends_at(item):
    """'Ends at 14:35' like Kodi/AF3: now + what is left to watch."""
    import datetime
    resume = item.get('resume') or {}
    left = (resume.get('total') or item.get('runtime') or 0) - (resume.get('position') or 0)
    if left <= 0:
        return ''
    end = datetime.datetime.now() + datetime.timedelta(seconds=left)
    fmt = '%I:%M %p' if '%I' in xbmc.getRegion('time') else '%H:%M'
    return S.get(S.ENDS_AT, end.strftime(fmt).lstrip('0'))


_similar = {}                       # Plex id -> Plex ids of similar titles, for this session


def similar_keys(rk):
    if rk not in _similar:
        found = plex.request(f'/library/metadata/{rk}/similar')['MediaContainer'].get('Metadata') or []
        _similar[rk] = [f['ratingKey'] for f in found if f.get('ratingKey')]
    return _similar[rk]


def poster_item(movie, label=''):
    li = xbmcgui.ListItem(label or movie['title'], offscreen=True)
    li.setArt(movie['art'])
    li.setProperty('movieid', str(movie['id']))
    return li


def short_plot(text, limit=200):
    """Plex shows three lines and an ellipsis; never scroll."""
    text = ' '.join((text or '').split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(' ', 1)[0].rstrip(',;:.-–') + '…'


def join(*parts, sep='    '):
    return sep.join(p for p in parts if p)


def ratings_text(item):
    names = {'imdb': 'IMDb', 'themoviedb': 'TMDb', 'tmdb': 'TMDb', 'tomatometerallcritics': 'Rotten Tomatoes',
             'trakt': 'Trakt', 'tvdb': 'TVDB'}
    ratings = sorted((item.get('ratings') or {}).items(), key=lambda kv: not kv[1].get('default'))
    parts = [f"{names.get(k, k.upper())} {v['rating'] * 10:.0f}%" if k in ('themoviedb', 'tmdb') else
             f"{names.get(k, k.upper())} {v['rating']:.1f}" for k, v in ratings if v.get('rating')][:1]
    if not parts and item.get('rating'):
        parts.append(f"{item['rating']:.1f}")
    return '     '.join(parts)   # the user's own rating is shown as stars (property 'urating')


@functools.lru_cache(None)
def language_code(code):
    return (xbmc.convertLanguage(code, xbmc.ISO_639_1) or code).upper()


def stream_badges(streamdetails):
    sd = streamdetails or {}
    video, audio, subs = (sd.get('video') or [{}])[0], (sd.get('audio') or [{}])[0], sd.get('subtitle') or []
    width = video.get('width') or 0
    res = '4K' if width >= 3200 else '1080p' if width >= 1800 else '720p' if width >= 1200 else 'SD' if width else ''
    if video.get('hdrtype'):
        res = join(res, video['hdrtype'].upper().replace('DOLBYVISION', 'DV'), sep=' ')
    ch = audio.get('channels') or 0
    layout = {1: 'MONO', 2: 'STEREO', 6: '5.1', 8: '7.1'}.get(ch, f'{ch}CH' if ch else '')
    codec = (audio.get('codec') or '').upper().replace('DTSHD_MA', 'DTS-HD').replace('DTSHD_HRA', 'DTS-HD').replace('TRUEHD', 'TrueHD')
    langs = [language_code(s['language']) for s in subs if s.get('language')]
    sub = ('CC ' + ', '.join(dict.fromkeys(langs))[:18]) if langs else ''
    return join(layout, codec, sep=' '), res, sub


def watched_state(item):
    if 'watchedepisodes' in item:   # show
        return bool(item.get('episode')) and item.get('watchedepisodes') == item.get('episode')
    return (item.get('playcount') or 0) > 0


def set_common(li, item, art=True):
    if art:   # re-setting unchanged art makes Kodi reload the textures (blank thumbs for seconds)
        li.setArt(item.get('art') or {})
    audio, res, sub = stream_badges(item.get('streamdetails'))
    li.setProperties({'b_res': res, 'b_audio': audio, 'b_subs': sub, 'plot': short_plot(item.get('plot')),
                      'watched_label': ('✓ ' + S.get(S.WATCHED)) if watched_state(item) else '',
                      'ratings': ratings_text(item), 'remaining': remaining(item.get('resume')),
                      'urating': str(item.get('userrating') or '')})
    tag = li.getVideoInfoTag()
    resume = item.get('resume') or {}
    if resume.get('position'):
        tag.setResumePoint(resume['position'], resume.get('total') or 0)
    tag.setPlaycount(item.get('playcount') or 0)


# ---------------------------------------------------------------- window
class Details(xbmcgui.WindowXMLDialog):
    """A dialog (not a full window) so the Arctic Fuse hub stays rendered underneath: the page fades in
    over it and out again, instead of Kodi switching to an empty screen in between."""
    def __init__(self, *args, **kwargs):
        self.stack = kwargs.get('stack') or []   # previous states for Back
        self.state = kwargs.get('state')
        self._play_focus = kwargs.get('focus')
        self._pending = None                  # (kind, id, Event) from Play until the page is back from the video
        self.episodes = []
        self.seasons = []
        self.show = None
        self.collections = []    # of the film (sets.py), those with a tile in its row
        self.item = None         # movie/show dict for the data list
        self._initial_item = kwargs.get('initial_item') or {}
        self._prefetch = kwargs.get('prefetch') or NO_PREFETCH
        self._open_started = kwargs.get('open_started', time.monotonic())
        self.parts = []          # (name, time) of the steps to the first frame, for the log
        self._sel = {}
        self._stop = threading.Event()
        self._controls = {}
        self._control_lock = threading.Lock()
        self._load_lock = threading.RLock()

    # ---------------- lifecycle
    def getControl(self, control_id):
        """One wrapper per control. Kodi creates it on the first call; when the selection watcher and the page asked
        for the same list at the same moment each got its own, one of them without the items: the episode page
        stayed empty ('Index out of range')."""
        with self._control_lock:
            if control_id not in self._controls:
                self._controls[control_id] = super().getControl(control_id)
            return self._controls[control_id]

    def render_first(self):
        """The first render, tried twice: an unanswered request must not leave an empty page behind."""
        for last in (False, True):
            try:
                self.render(self.state)
                return True
            except Exception as exc:
                log(f'details {self.state}: {exc!r}', xbmc.LOGERROR)
                if not last:
                    self._prefetch = NO_PREFETCH
                    xbmc.sleep(150)
        self.close()
        return False

    def onInit(self):
        if getattr(self, '_ready', False):
            self._closing = False
            self.setProperty('closing', '')
            self.setProperty('starting', '')
            self.setProperty('reveal', '')
            threading.Timer(0.5, lambda: self.setProperty('instant', '')).start()
            threading.Timer(1.2, lambda: self.setProperty('fromvideo', '')).start()
            if self._stop.is_set():      # close() for playback ended the selection watcher: restart it
                self._stop.clear()
                threading.Thread(target=self._watch, daemon=True).start()
            # back from the player (Kodi re-inits the window and moves focus to the default control):
            # restore the focus we had when playback started, then refresh progress/watched in place.
            # the player went on to other episodes (Up Next / next button): the page follows to the last one
            self.follow_played()
            if getattr(self, '_play_focus', None):
                self.focus(self._play_focus)
            # PKC writes the resume point a moment after stop, so refresh once more shortly after.
            self.refresh()
            threading.Timer(2.5, lambda: None if self._stop.is_set() else self.refresh()).start()
            HOME.setProperty(player.IN_PLACE, '1')
            return
        self._ready = True
        self.parts.append(('window', time.monotonic()))
        self.setProperty('l_seasons', S.get(S.SEASONS))
        self.setProperty('l_cast', S.get(S.CAST))
        self.setProperty('l_rate', S.get(S.RATE))
        if not self.render_first():
            return
        self.setProperty('ready', '1')   # content fades in as one piece once everything is filled
        if self.getProperty('still') == '1':
            HOME.setProperty(self.below, '1')    # and what lies on the picture below goes in the same moment
        parts = [*self.parts, ('page', time.monotonic())]
        log(f"details ready {self.state['page']} in {(parts[-1][1] - self._open_started) * 1000:.0f} ms (" + ', '.join(
            f'{name} {(at - before) * 1000:.0f}' for (name, at), (_, before) in zip(parts[1:], parts)) + ')')
        if self.start_at_once is not None:
            kind = 'movie' if self.state['page'] == 'movie' else 'episode'
            self.play(kind, self.state[kind + 'id'], self.start_at_once)
        if self.getProperty('instant'):
            threading.Timer(0.5, lambda: self.setProperty('instant', '')).start()
        if self._play_focus:          # reopened after playback: back where the user pressed Play
            self.focus(self._play_focus)
        threading.Thread(target=self._watch, daemon=True).start()

    def close_animated(self):
        """Back to the hub: play the whole close transition while the page is still open (the 'closing'
        property drives mirrored copies of the close animations), then remove it without animation. The hub
        gets its artwork before the page fades, so nothing underneath changes during the fade."""
        if getattr(self, '_closing', False):
            return
        self._closing = True
        if getattr(self, 'hub_sync', None):
            sync_hub(*self.hub_sync)
            # another title opened on the page (collection, similar): back to the hub's artwork while the
            # page fades, so the background has already crossfaded when the hub takes over
            values = self.hub_sync[1]
            if values.get('TMDbHelper.ListItem.BlurImage.Original') != self.getProperty('TMDbHelper.ListItem.BlurImage.Original'):
                for name, value in values.items():
                    if value and name.startswith('TMDbHelper.ListItem.BlurImage'):
                        self.setProperty(name, value)
                HOME.setProperty(PREFIX + 'fanart', values.get('TMDbHelper.ListItem.BlurImage.Original', ''))
        on_hub = getattr(self, 'hub_fanart', None)
        if on_hub and on_hub == HOME.getProperty(PREFIX + 'fanart') == self.getProperty('TMDbHelper.ListItem.BlurImage.Original') \
                and self._bg_key == self._hub_key:
            self.setProperty('still', '1')
        self.setProperty('closing', '1')
        if on_hub:
            HOME.setProperty(self.below + '_back', '1')   # its posters and texts come back while ours go
            HOME.clearProperty(self.below)
        xbmc.sleep(260)     # the longest of the close animations: 220 ms
        if on_hub and self.below == 'plexux_page':
            HOME.clearProperty('plexux_title_away')    # a frame before the page goes: never no title at all
            xbmc.sleep(50)
        self.close()

    def close(self):
        self._stop.set()
        if getattr(self, 'hub_sync', None) and not getattr(self, 'reshow_after_playback', False):
            sync_hub(*self.hub_sync)   # TMDb Helper may have changed it meanwhile
        super().close()   # background properties stay for the close animation (open_state resets them)

    def _watch(self):
        """Poll list positions: Kodi gives no reliable 'selection changed' callback."""
        mon = xbmc.Monitor()
        while not self._stop.is_set() and not mon.abortRequested():
            try:
                self._check_selection()
            except Exception as exc:
                log(f'watch: {exc!r}', xbmc.LOGWARNING)
            mon.waitForAbort(0.1)
        if mon.abortRequested():
            # add-on stopped/updated: never leave an empty (grey) window behind
            self.close()

    def focus(self, control_id):
        """Controls of a page only become focusable after its visibility condition updated."""
        self._want_focus = (control_id, time.time() + 1.5)
        self.setFocusId(control_id)

    def _check_selection(self):
        want = getattr(self, '_want_focus', None)
        if want:
            if self.getFocusId() == want[0] or time.time() > want[1]:
                self._want_focus = None
            else:
                self.setFocusId(want[0])
        page = self.state['page']
        if page == 'episodes':
            pos = self.getControl(L_SEASONS).getSelectedPosition()
            if self.getFocusId() == L_SEASONS and pos != self._sel.get('season') and pos >= 0:
                self._sel['season'] = pos
                self._sel['season_changed'] = time.time()
            if self._sel.get('season_changed') and time.time() - self._sel['season_changed'] > 0.18:
                self._sel['season_changed'] = None
                season = self.seasons[pos]['season']
                if season != self.state['season']:
                    self.state['season'] = season
                    self.state['episodeid'] = None
                    self.load_episodes(focus=False)
            if time.time() < self._sel.get('lock', 0):
                return
            epos = self.getControl(L_EPISODES).getSelectedPosition()
            if epos != self._sel.get('episode') and 0 <= epos < len(self.episodes):
                self._sel['episode'] = epos
                self._sel['act_at'] = time.time() + 0.7
                self.fill_buttons()
            if self._sel.get('act_at') and time.time() > self._sel['act_at']:
                self._sel['act_at'] = None
                ep = self.current_episode()
                rk = ep and plex.plex_id(ep.get('file'))
                if rk:
                    self.load_activity(rk)

    # ---------------- navigation
    def push(self, state):
        self.stack.append(dict(self.state))
        self.render(state)

    def onAction(self, action):
        if self._pending:
            if action.getId() in (xbmcgui.ACTION_NAV_BACK, xbmcgui.ACTION_PREVIOUS_MENU, player.ACTION_STOP):
                self.cancel_start()
            return
        if action.getId() in (xbmcgui.ACTION_NAV_BACK, xbmcgui.ACTION_PREVIOUS_MENU):
            if action.getId() == xbmcgui.ACTION_NAV_BACK and self.getFocusId() in (L_CAST, L_COLLECTION, L_SIMILAR):
                return self.setFocusId(L_BUTTONS)
            if self.stack and action.getId() == xbmcgui.ACTION_NAV_BACK:
                return self.render(self.stack.pop())
            return self.close_animated()
        if action.getId() == xbmcgui.ACTION_CONTEXT_MENU:
            return self.more()

    def onClick(self, control_id):
        if self._pending:                # the page lies under the waiting screen, or under the video already
            return
        if control_id == L_EPISODES:
            ep = self.current_episode()
            if ep:
                self.play('episode', ep['episodeid'], True, L_EPISODES)
        elif control_id == L_SEASONS:
            self.focus(L_EPISODES)
        elif control_id == L_SHOW_SEASONS:
            s = self.seasons[self.getControl(L_SHOW_SEASONS).getSelectedPosition()]
            self.push({'page': 'episodes', 'tvshowid': self.state['tvshowid'], 'season': s['season'], 'episodeid': None})
        elif control_id in (L_COLLECTION, L_SIMILAR):
            li = self.getControl(control_id).getSelectedItem()
            if li and li.getProperty('collection'):
                self.open_collection(self.collections[int(li.getProperty('collection'))])
            elif li and li.getProperty('movieid') and int(li.getProperty('movieid')) != self.state.get('movieid'):
                self.push({'page': 'movie', 'movieid': int(li.getProperty('movieid'))})
        elif control_id in (310, 311):   # star pill in the rating row
            self.btn_rate()
        elif control_id == L_BUTTONS:
            self._play_focus = L_BUTTONS
            li = self.getControl(L_BUTTONS).getSelectedItem()
            getattr(self, 'btn_' + li.getProperty('action'))()

    # ---------------- rendering
    def render(self, state):
        self.state = state
        self.setProperty('page', state['page'])
        self._sel = {}
        if state['page'] == 'movie':
            self.load_movie()
        elif state['page'] == 'show':
            self.load_show()
        else:
            self.load_episodes(focus=True)

    def get_item(self, kind, dbid, properties):
        item = self._initial_item
        if item.get(kind + 'id') == dbid:
            self._initial_item = {}
            return item
        return ops.get(kind, dbid, properties)

    def set_background(self, fanart, rating_key, logo=None):
        """Fanart now; Plex UltraBlur colours and the Plex user rating arrive in the background."""
        page = self.state['page']
        if rating_key and rating_key == getattr(self, '_bg_key', None):
            # same title (e.g. show <-> season): keep colours/fanart so nothing flashes
            self.apply_plex_meta(page, getattr(self, '_bg_md', {}))
            return
        first = getattr(self, '_bg_key', None) is None
        if first and not hasattr(self, '_hub_key'):
            self._hub_key = rating_key
        self._bg_key, self._bg_md = rating_key, {}
        self.show_art(plain_url(fanart))
        if not (first and HOME.getProperty(PREFIX + 'logo')):   # keep the hub's logo for the opening title
            HOME.setProperty(PREFIX + 'logo', artwork.ready(artwork.LOGO, plain_url(logo)) or plain_url(logo))
        # colours prepared by open_state for this title stay; for another title the old ones must go
        if rating_key != HOME.getProperty(PREFIX + 'rk'):
            HOME.setProperty(PREFIX + 'rk', rating_key or '')
            known = warm.colours(rating_key)
            if known:
                self.apply_colors(known)
            else:
                for name in ('c_tl', 'c_tr', 'c_bl'):
                    HOME.clearProperty(PREFIX + name)
        if rating_key:
            def fetch():
                md = plex.metadata(rating_key)
                if self._stop.is_set() or self._bg_key != rating_key:
                    return
                self._bg_md = md
                if md.get('UltraBlurColors'):
                    self.apply_colors(md['UltraBlurColors'])
                self.apply_plex_meta(self.state['page'], md)
            threading.Thread(target=fetch, daemon=True).start()

    def restore_background(self):
        """Pages on top (a collection and its films) showed their own artwork."""
        item = self.show or self.item or {}
        art = item.get('art') or {}
        self._bg_key = None
        HOME.clearProperty(PREFIX + 'logo')
        self.set_background(art.get('fanart'), self.state['rk'], art.get('clearlogo'))

    def show_art(self, fanart):
        """This title's artwork in Arctic Fuse's background (its $VAR[Image_Background] reads the dialog's
        TMDb Helper properties; the hub underneath reads the same ones)."""
        if fanart != getattr(self, 'hub_fanart', None):
            self.setProperty('still', '')       # another title than the hub's
        HOME.setProperty(PREFIX + 'fanart', fanart)
        self.setProperty('TMDbHelper.ListItem.BlurImage.Original', fanart)
        blur = blur_for(fanart)
        HOME.setProperty(PREFIX + 'blur', blur)
        if blur or not fanart or not xbmc.getCondVisibility('Skin.HasSetting(TMDbHelper.EnableBlur)'):
            if blur:
                self.setProperty('TMDbHelper.ListItem.BlurImage', blur)
            return

        def make():
            artwork.make([(artwork.BLUR, fanart)])
            made = blur_for(fanart)
            if made and self.getProperty('TMDbHelper.ListItem.BlurImage.Original') == fanart:
                HOME.setProperty(PREFIX + 'blur', made)
                self.setProperty('TMDbHelper.ListItem.BlurImage', made)
        threading.Thread(target=make, daemon=True).start()

    def set_activity(self, people):
        """Plex style, but compact: two short names, then '+N' for everyone else."""
        def short(name):
            return name.split()[0] if len(name) > 14 and ' ' in name else name[:18]
        if all(p.get('me') for p in people):
            people = []   # only the user's own activity: nothing worth showing
        names = [S.get(S.YOU) if p.get('me') else short(p['name']) for p in people]
        text = ''
        if names:
            text = ', '.join(names[:2]) + (f'  +{len(names) - 2}' if len(names) > 2 else '')
            text = S.get(S.ACTIVITY_FROM, text)
        for i in range(3):
            self.setProperty(f'act_a{i + 1}', people[i]['avatar'] if i < len(people) else '')
        self.setProperty('act_text', text)

    def load_activity(self, rating_key, guid=None):
        """Friends' activity for a title, cached per ratingKey; ignores late answers for other titles."""
        cache = self.__dict__.setdefault('_activity', {})
        self._activity_key = rating_key
        if rating_key in cache:
            return self.set_activity(cache[rating_key])
        self.set_activity([])

        def fetch():
            people = plex.activity(guid or plex.metadata(rating_key).get('guid'))
            cache[rating_key] = people
            if self._activity_key == rating_key:
                self.set_activity(people)
        threading.Thread(target=fetch, daemon=True).start()

    def apply_plex_meta(self, page, md):
        if page != 'episodes' and md.get('ratingKey'):
            self.load_activity(md['ratingKey'], md.get('guid'))
        data = self.getControl(L_DATA)
        if page != 'episodes' and md.get('userRating') and data.size():
            li = data.getListItem(0)
            if not li.getProperty('urating'):
                li.setProperty('urating', str(int(round(md['userRating']))))

    def fetch_episode_ratings(self, season):
        """Plex user ratings for the shown season (PKC doesn't sync them into Kodi reliably)."""
        eps = list(self.episodes)
        first = next((plex.plex_id(e.get('file')) for e in eps if plex.plex_id(e.get('file'))), None)
        if not first:
            return
        parent = plex.metadata(first).get('parentRatingKey')
        if not parent:
            return
        try:
            children = plex.request(f'/library/metadata/{parent}/children')['MediaContainer'].get('Metadata') or []
        except Exception as exc:
            log(f'season ratings: {exc!r}', xbmc.LOGWARNING)
            return
        rated = {c['ratingKey']: c['userRating'] for c in children if c.get('userRating')}
        if not rated or self.state.get('season') != season or self.state['page'] != 'episodes':
            return
        lst = self.getControl(L_EPISODES)
        for i, ep in enumerate(eps):
            r = rated.get(plex.plex_id(ep.get('file')))
            if r and i < lst.size() and not lst.getListItem(i).getProperty('urating'):
                lst.getListItem(i).setProperty('urating', str(int(round(r))))

    def apply_colors(self, c):
        apply_colors(c)

    def fill_cast(self, cast):
        lst = self.getControl(L_CAST)
        self.setProperty('no_cast', '' if cast else '1')     # the similar films move up into the gap
        lst.reset()
        items = []
        for c in (cast or [])[:25]:
            li = xbmcgui.ListItem(c.get('name', ''), c.get('role', ''), offscreen=True)
            li.setArt({'thumb': c.get('thumbnail', '')})
            items.append(li)
        lst.addItems(items)

    def set_data_item(self, props, item):
        li = xbmcgui.ListItem(props.get('title', ''), offscreen=True)
        set_common(li, item)
        li.setProperties(props)
        lst = self.getControl(L_DATA)
        lst.reset()
        lst.addItem(li)

    # movie ----------------------------------------------------------
    def load_movie(self):
        m = self.get_item('movie', self.state['movieid'], MOVIE_PROPS)
        self.item = m
        self.state['rk'] = plex.plex_id(m.get('file'))
        self.set_data_item({
            'title': m['title'],
            'meta': join(str(m.get('year') or ''), fmt_duration(m.get('runtime')), m.get('mpaa', '').replace('Rated ', ''),
                         ends_at(m)),
            'genres': ', '.join((m.get('genre') or [])[:3]),
            'director': S.get(S.DIRECTED, ', '.join(m['director'])) if m.get('director') else '',
        }, m)
        self.set_background((m.get('art') or {}).get('fanart'), self.state['rk'], (m.get('art') or {}).get('clearlogo'))
        self.fill_cast(m.get('cast'))
        self.fill_movie_rows(m)
        self.fill_buttons()
        self.focus(L_BUTTONS)

    @staticmethod
    def collection_item(index, c):
        li = xbmcgui.ListItem(S.get(S.N_FILMS, c['count']), offscreen=True)
        li.setArt({'poster': plex.image_url(c['thumb'], 480, 720)})
        li.setProperties({'collection': str(index), 'all': S.get(S.SHOW_ALL), 'name': c['title']})
        return li

    def open_collection(self, c):
        from resources.lib import library
        self._play_focus = self.getFocusId()
        under = {name: self.getProperty(name) for name in HUB_PROPERTIES}
        library.open_collection(plex.metadata(self.state['rk'])['librarySectionID'], c, under, on_playback=self.make_room,
                                on_close=self.restore_background)

    def make_room(self, starting=False):
        """A video starts from a page on top of this one (a film out of a collection): a dialog would stay on top of it.
        starting: the video was asked for right now and no page on top waits for it."""
        self.hidden = 'video' if starting else 'page'
        self.setProperty('instant', '1')
        self.reshow_after_playback = True       # (close keeps the hub's artwork)
        self.close()
        if self.on_playback:
            self.on_playback()

    def fill_movie_rows(self, m):
        """Collection (Kodi movie set) and 'More Like This' (Plex similar, only titles in the library)."""
        coll = self.getControl(L_COLLECTION)
        coll.reset()
        rk, movieid = self.state.get('rk'), m['movieid']
        # room for the row before the page is shown: when it came later, the cast below it jumped down
        known = plex.cached_metadata(rk)
        room = bool(sets.of_movie(known)) if known.get('librarySectionID') and sets.known(known['librarySectionID']) else \
            bool(m.get('setid'))
        self.setProperty('has_collection', '1' if room else '')
        self.setProperty('l_collection', '')
        self.collections = []
        sim = self.getControl(L_SIMILAR)
        sim.reset()
        self.setProperty('l_similar', S.get(S.MORE_LIKE_THIS))

        def current():
            return self.state.get('movieid') == movieid and not self._stop.is_set()

        def fetch():
            # below the fold: filled after the first frame
            found = sets.of_movie(plex.metadata(rk))
            movies = []
            if found:
                try:
                    keys = sets.members(found[0]['rk'])
                    with store.connect() as db:
                        movies = store.movies_by_plex_ids(db, keys)
                except Exception as exc:
                    log(f'collection: {exc!r}', xbmc.LOGWARNING)
            if not current():
                return
            self.setProperty('has_collection', '1' if len(movies) > 1 else '')
            if len(movies) > 1:
                self.collections = found[:3]
                self.setProperty('l_collection', S.get(S.COLLECTION, found[0]['title']))
                # first the way into the whole collection (and the bigger ones the film is in), then its films.
                # titles in a collection all start alike ("Ich - Einfach u..."): the year tells them apart
                coll.addItems([self.collection_item(i, c) for i, c in enumerate(self.collections)] +
                              [poster_item(x, x['premiered'][:4]) for x in movies])

        def fetch_similar():
            # on its own: the server takes its time for this one, and the page scrolls further when the row is there
            try:
                keys = similar_keys(rk)
            except Exception as exc:
                return log(f'similar: {exc!r}', xbmc.LOGWARNING)
            with store.connect() as db:
                items = store.movies_by_plex_ids(db, keys)
            if current():
                sim.addItems([poster_item(x) for x in items if x['id'] != movieid][:20])
        if rk:
            for work in (fetch, fetch_similar):
                threading.Thread(target=work, daemon=True).start()

    # show -----------------------------------------------------------
    def load_show(self):
        s = self.get_item('tvshow', self.state['tvshowid'], SHOW_PROPS)
        self.item = self.show = s
        self.state['rk'] = plex.plex_id(s.get('file'))
        n = s.get('season') or 0
        self.set_data_item({
            'title': s['title'],
            'meta': join(str(s.get('year') or ''), s.get('mpaa', '').replace('Rated ', ''),
                         (S.get(S.N_SEASONS, n) if n != 1 else S.get(S.ONE_SEASON)) if n else ''),
            'genres': ', '.join((s.get('genre') or [])[:3]),
        }, s)
        self.set_background((s.get('art') or {}).get('fanart'), self.state['rk'], (s.get('art') or {}).get('clearlogo'))
        self.load_seasons()
        lst = self.getControl(L_SHOW_SEASONS)
        same_show = getattr(self, '_season_list_show', None) == s['tvshowid'] and lst.size() == len(self.seasons)
        if not same_show:
            # new show: build the rows; back from one of its seasons: keep them (rebuilding reloads posters)
            self.fill_cast(s.get('cast'))
            lst.reset()
            lst.addItems([xbmcgui.ListItem(se['label'], offscreen=True) for se in self.seasons])
            self._season_list_show = s['tvshowid']
        for i, se in enumerate(self.seasons):
            li = lst.getListItem(i)
            if not same_show:
                li.setArt(se.get('art') or {})
            unwatched = (se.get('episode') or 0) - (se.get('watchedepisodes') or 0)
            li.setProperties({'badge': str(unwatched) if unwatched > 0 else '', 'watched': '' if unwatched > 0 else '1'})
            # the bar on the poster: only while a season is under way
            watched, total = se.get('watchedepisodes') or 0, se.get('episode') or 0
            li.getVideoInfoTag().setResumePoint(watched if 0 < watched < total else 0, total or 1)
        self.fill_buttons()
        self.focus(L_SHOW_SEASONS if same_show else L_BUTTONS)

    def load_seasons(self):
        tvshowid = self.state['tvshowid']
        seasons = self._prefetch.take('seasons', tvshowid)
        self.seasons = seasons if seasons is not None else query_seasons(tvshowid)

    # episodes -------------------------------------------------------
    def load_episodes(self, focus=True):
        with self._load_lock:            # a season change (watcher) while the page itself loads
            began = time.monotonic()
            self._load_episodes(focus)
            log(f'{len(self.episodes)} episodes of season {self.state["season"]} in {(time.monotonic() - began) * 1000:.0f} ms')

    def _load_episodes(self, focus):
        tvshowid = self.state['tvshowid']
        tabs = self.getControl(L_SEASONS)
        # (re)build header data when the show changed or the tabs are empty (e.g. coming from the show page)
        if not self.show or self.show.get('tvshowid') != tvshowid or tabs.size() != len(self.seasons) or not tabs.size():
            if not self.show or self.show.get('tvshowid') != tvshowid:
                self.show = self.get_item('tvshow', tvshowid, SHOW_PROPS)
            self.load_seasons()
            tabs.reset()
            tabs.addItems([xbmcgui.ListItem(s['label'], offscreen=True) for s in self.seasons])
            self.fill_cast(self.show.get('cast'))
            self.state['rk'] = plex.plex_id(self.show.get('file'))
            self.set_background((self.show.get('art') or {}).get('fanart'), self.state['rk'],
                                (self.show.get('art') or {}).get('clearlogo'))
        tabs = self.getControl(L_SEASONS)
        for i, s in enumerate(self.seasons):
            tabs.getListItem(i).setProperty('active', '1' if s['season'] == self.state['season'] else '')
            if s['season'] == self.state['season'] and tabs.getSelectedPosition() != i:
                tabs.selectItem(i)
                self._sel['season'] = i

        self.setProperty('loading', '1')
        episodes = self._prefetch.take(('episodes', self.state['season']), tvshowid)
        self.episodes = episodes if episodes is not None else query_episodes(tvshowid, self.state['season'])
        mpaa = (self.show.get('mpaa') or '').replace('Rated ', '')
        items = []
        for ep in self.episodes:
            li = xbmcgui.ListItem(ep['title'], offscreen=True)
            set_common(li, ep)
            art = dict(ep.get('art') or {})
            li.setArt({'thumb': art.get('thumb', ''), 'clearlogo': art.get('tvshow.clearlogo', '')})
            li.setProperties({
                'title': ep.get('showtitle', ''),
                'subtitle': ep['title'],
                'meta': join(f"S{ep['season']} E{ep['episode']}", S.date(ep.get('firstaired', '')),
                             fmt_duration(ep.get('runtime')), mpaa),
                'director': S.get(S.DIRECTED, ', '.join(ep['director'])) if ep.get('director') else '',
                'badge': S.get(S.EPISODE_N, ep['episode']),
                'watched': '1' if ep.get('playcount') else '',
            })
            items.append(li)
        lst = self.getControl(L_EPISODES)
        lst.reset()
        lst.addItems(items)
        self.setProperty('loading', '')
        threading.Thread(target=self.fetch_episode_ratings, args=(self.state['season'],), daemon=True).start()

        # focus: requested episode, else first unwatched (Plex behaviour), else first
        target = 0
        for i, ep in enumerate(self.episodes):
            if ep['episodeid'] == self.state.get('episodeid'):
                target = i
                break
        else:
            target = next((i for i, ep in enumerate(self.episodes) if not ep.get('playcount')), 0)
        lst.selectItem(target)
        self._sel['episode'] = target
        self._sel['lock'] = time.time() + 0.6
        self._sel['act_at'] = time.time() + 0.3
        self.fill_buttons()
        if focus:
            self.focus(L_EPISODES)

    def follow_played(self):
        epid = player.last_episode()
        cur = self.current_episode() if self.state['page'] == 'episodes' else None
        if not cur or not epid or epid == cur['episodeid']:
            return
        ep = ops.get('episode', epid, ['tvshowid', 'season'])
        if ep.get('tvshowid') != self.state['tvshowid']:
            return
        self.state['episodeid'] = epid
        if ep.get('season') != self.state['season']:
            self.state['season'] = ep['season']
            self.load_episodes(focus=False)
            return
        pos = next((i for i, e in enumerate(self.episodes) if e['episodeid'] == epid), None)
        if pos is not None:
            self.getControl(L_EPISODES).selectItem(pos)
            self._sel['episode'] = pos
            self._sel['lock'] = time.time() + 0.6
            self.fill_buttons()

    def current_episode(self):
        # the tracked position is authoritative: getSelectedPosition() lags right after selectItem()
        pos = self._sel.get('episode', self.getControl(L_EPISODES).getSelectedPosition())
        return self.episodes[pos] if 0 <= pos < len(self.episodes) else None

    # ---------------- buttons
    def fill_buttons(self):
        page = self.state['page']
        target = self.current_episode() if page == 'episodes' else self.item
        buttons = []
        if page == 'show':
            nxt = self.next_episode()
            buttons.append(('play', GLYPH_PLAY, S.get(S.RESUME if nxt and (nxt.get('resume') or {}).get('position') else S.PLAY),
                            f"S{nxt['season']} E{nxt['episode']}" if nxt else ''))
            buttons.append(('shuffle', GLYPH_SHUFFLE, S.get(S.SHUFFLE), ''))
        elif target:
            rem = remaining(target.get('resume'))
            buttons.append(('play', GLYPH_PLAY, S.get(S.RESUME if rem else S.PLAY), rem))
            if rem:
                buttons.append(('restart', GLYPH_RESTART, S.get(S.RESTART), ''))
            if page == 'movie' and target.get('trailer'):
                buttons.append(('trailer', GLYPH_FILM, S.get(S.TRAILER), ''))
        if target:
            watched = (target.get('playcount') or 0) > 0 if page != 'show' else \
                target.get('episode') and target.get('watchedepisodes') == target.get('episode')
            buttons.append(('watched', GLYPH_CHECKED if watched else GLYPH_CHECK,
                            S.get(S.UNWATCHED_MARK if watched else S.WATCHED_MARK), ''))
            buttons.append(('rate', GLYPH_STAR, S.get(S.RATE),
                            S.get(S.YOUR_RATING, f"{target['userrating'] / 2:g}") if target.get('userrating') else ''))
        buttons.append(('more', GLYPH_MORE, S.get(S.MORE), ''))

        lst = self.getControl(L_BUTTONS)
        keep = lst.getSelectedPosition()
        lst.reset()
        items = []
        for action, glyph, label, label2 in buttons:
            li = xbmcgui.ListItem(label, label2, offscreen=True)
            li.setProperties({'glyph': glyph, 'action': action})
            items.append(li)
        self.setProperty('nbtn', str(len(items)))
        lst.addItems(items)
        # keep the position while the user is in the row (e.g. after toggling watched), else start at Play
        lst.selectItem(keep if 0 <= keep < len(items) and self.getFocusId() == L_BUTTONS else 0)

    def next_episode(self):
        nxt = self._prefetch.take('next', self.state['tvshowid'])
        return nxt if nxt is not None else ops.next_episode(self.state['tvshowid'])

    def target(self):
        """(kind, id, dict) of what the buttons act on."""
        page = self.state['page']
        if page == 'episodes':
            ep = self.current_episode()
            return 'episode', ep and ep['episodeid'], ep
        if page == 'movie':
            return 'movie', self.item['movieid'], self.item
        return 'tvshow', self.item['tvshowid'], self.item

    def colors(self):
        return {k: HOME.getProperty(PREFIX + p)[2:] for k, p in (('topLeft', 'c_tl'), ('topRight', 'c_tr'), ('bottomLeft', 'c_bl'))}

    def btn_play(self):
        kind, dbid, _ = self.target()
        if kind == 'tvshow':
            nxt = self.next_episode()
            if nxt:
                self.play('episode', nxt['episodeid'], True)
        else:
            self.play(kind, dbid, True)

    def btn_restart(self):
        kind, dbid, _ = self.target()
        self.play(kind, dbid, False)

    def btn_trailer(self):
        xbmc.executebuiltin(f"PlayMedia({self.item['trailer']})")

    def btn_shuffle(self):
        self._play_focus = L_BUTTONS
        episodeid = ops.random_episode(self.state['tvshowid'])
        if episodeid:
            self.play('episode', episodeid, False)

    def play(self, kind, dbid, resume, focus=L_BUTTONS):
        """A dialog would stay on top of the video: hide the page while it plays and show the very same
        (still filled) page again afterwards - no rebuild, no loading screen."""
        if self._pending:
            return
        title = (self.show or self.item or {}).get('title', '')
        ep = self.current_episode() if kind == 'episode' and self.state['page'] == 'episodes' else None
        if kind == 'episode' and not ep:
            e = ops.get('episode', dbid, ['season', 'episode', 'title', 'file'])
            ep = e
        if ep:
            sub = f"S{ep['season']} E{ep['episode']}  ·  {ep.get('title', '')}"
        else:   # movie
            m = self.item or {}
            sub = join(str(m.get('year') or ''), fmt_duration(m.get('runtime')))
        if not versions.settle(plex.plex_id((ep or self.item or {}).get('file')), title, sub if ep else str(self.item.get('year') or ''),
                               (self.show or self.item or {}).get('art'), ask=True):
            return
        self._play_focus = focus
        # waiting screen: title + episode while the player starts
        self.setProperty('w_title', title)
        self.setProperty('w_sub', sub)
        # local copies from Kodi's cache: remote images vanished for a moment when the video started (ops.local_art)
        self.getControl(L_WAIT_FANART).setImage(ops.local_art(HOME.getProperty(PREFIX + 'fanart')))
        self.getControl(L_WAIT_LOGO).setImage(ops.local_art(HOME.getProperty(PREFIX + 'logo')))
        self.setProperty('ending', '')
        self._play_started = time.time()
        self._gui_mode = xbmc.getInfoLabel('System.ScreenMode')   # the closing screen waits to get back here
        self.setProperty('dark', '')
        HOME.setProperty('plexux_waiting', '1')   # no busy spinner over the waiting screen
        self.setProperty('starting', '1')   # the waiting screen fades in over the page
        cancelled = threading.Event()
        self._pending = (kind, dbid, cancelled)
        threading.Thread(target=self._start, args=(kind, dbid, resume, cancelled), daemon=True).start()

    def cancel_start(self):
        """Back or Stop on the waiting screen: it fades away again, and the video must not come up any more."""
        kind, dbid, cancelled = self._pending
        cancelled.set()
        self._pending = None
        self.setProperty('starting', '')
        self.setProperty('dark', '')
        HOME.clearProperty('plexux_waiting')
        ops.cancel_start(kind, dbid)

    def _start(self, kind, dbid, resume, cancelled):
        # Kodi stalls its drawing for a moment when it starts something: the fade into the waiting screen jumped half-way.
        # Most of it is done after 350 ms (450 ms in the skin file).
        if cancelled.wait(START_AFTER):
            return
        ops.play(kind, dbid, resume, cancelled, fade=0.25)
        if not cancelled.is_set():
            self._close_when_playing(cancelled)

    def _close_when_playing(self, cancelled):
        """Dissolve the waiting screen into the video once its picture moves. When Kodi changes the TV's refresh
        rate for the video (the TV shows no picture while it locks on to the new rate), the screen turns black
        behind the TV's black: what comes after it is the video fading in, not the waiting screen a second time.
        (0.6.4 switched the rate before the start with a black clip: stopping that clip while PKC wrote to Kodi's
        database froze Kodi three times on 2026-10-21, and the black came before the waiting screen.)"""
        mon, kodi, end = xbmc.Monitor(), xbmc.Player(), time.time() + 30
        switched = False

        def watch_switch():
            nonlocal switched
            if not switched and xbmc.getInfoLabel('System.ScreenMode') not in ('', self._gui_mode):
                switched = True
                self.setProperty('dark', '1')

        def called_off():
            if HOME.getProperty(ops.CALL_OFF) and not cancelled.is_set():
                self.cancel_start()
            return cancelled.is_set()
        while time.time() < end and not mon.abortRequested():
            if called_off():
                return
            watch_switch()
            if kodi.isPlayingVideo() and xbmc.getCondVisibility('Window.IsActive(fullscreenvideo)'):
                break
            mon.waitForAbort(0.05)
        else:   # playback never started: stay on the page
            self._pending = None
            self.setProperty('starting', '')
            self.setProperty('dark', '')
            HOME.clearProperty('plexux_waiting')
            return
        # the player runs before the picture does (refresh rate switch, first frames): dissolve only into
        # a moving picture, otherwise the fade ends on black. After a switch Kodi holds the picture back for the
        # TV ('delay after change of refresh rate'): fade in as soon as it moves, the TV is back by then.
        last, moving_since, end = None, None, time.time() + 10
        while time.time() < end and not mon.abortRequested():
            if called_off():
                return
            watch_switch()
            try:
                now = kodi.getTime()
            except RuntimeError:
                break
            if last is not None and now > last:
                moving_since = moving_since or time.time()
                if time.time() - moving_since >= (0.2 if switched else 0.4):
                    break
            last = now
            mon.waitForAbort(0.05)
        if called_off():
            return
        log(f"waiting screen dissolves {time.time() - getattr(self, '_play_started', time.time()):.1f} s after Play"
            f"{' (refresh rate switched)' if switched else ''}")
        HOME.clearProperty('plexux_waiting')
        self._video_mode = xbmc.getInfoLabel('System.ScreenMode')
        self.reshow_after_playback = True
        if getattr(self, 'on_playback', None):
            self.on_playback()
        # the page is still on top of the running video: let the waiting screen dissolve into it
        self.setProperty('reveal', '1')
        self.close()

    def finish_ending(self, stop_key):
        """Closing screen after playback: after Stop it fades in over the video (350 ms, CLOSE_FADE), the player
        stops behind it and the screen dissolves into the page refreshed underneath. When the TV goes back to the
        menu's refresh rate (e.g. 25 Hz video -> 4K 60 Hz) it shows no picture while it locks on: the screen turns
        black behind that black, and the page fades in once Kodi has its artwork again - no black of our own before
        the switch and no closing screen a second time after it. When the video ended by itself the screen is
        there at once."""
        mon = xbmc.Monitor()
        start = time.time()
        gui = getattr(self, '_gui_mode', '')
        # from the mode the video ran at: when it ended by itself Kodi may be back at the menu's mode already
        switching = player.switch_back_coming(gui, getattr(self, '_video_mode', ''))
        if stop_key:
            mon.waitForAbort(CLOSE_FADE)      # the screen has faded in over the running video
            self.setProperty('covered', '1')
            xbmc.executebuiltin('PlayerControl(Stop)')
        end = time.time() + 6
        while time.time() < end and xbmc.Player().isPlayingVideo() and not mon.abortRequested():
            mon.waitForAbort(0.05)
        stopped = time.time()
        while time.time() < end and switching and xbmc.getInfoLabel('System.ScreenMode') != gui \
                and not mon.abortRequested():
            mon.waitForAbort(0.05)
        back = time.time()
        if switching:
            self.setProperty('dark', '1')
            # Kodi lets go of the page's artwork with the old mode and loads it again only at the display reset,
            # after its 'delay after change of refresh rate' (page without background and thumbnails until then)
            mon.waitForAbort(player.tv_resync() + 0.2)
        else:
            # not before the page is filled under the screen: it showed for a moment, without its pictures
            page = time.time() + 1.5
            while time.time() < page and not HOME.getProperty(player.IN_PLACE) and not mon.abortRequested():
                mon.waitForAbort(0.05)
            # closing the player holds Kodi's drawing for about 0.4 s and throws every picture out of memory: a dissolve
            # begun in between was a hard cut to a page without pictures. A label is answered with the next frame.
            for _ in range(2):
                xbmc.getInfoLabel('System.ScreenMode')
            mon.waitForAbort(PICTURES)
        self.setProperty('ending', '')
        HOME.clearProperty('plexux_waiting')
        log(f'closing screen: player gone after {stopped - start:.1f} s, '
            f"{f'menu mode after {back - start:.1f} s, ' if switching else ''}page after {time.time() - start:.1f} s"
            f"{' (not back: ' + gui + ')' if switching and xbmc.getInfoLabel('System.ScreenMode') != gui else ''}")

    def btn_watched(self):
        """Toggle watched and update the page in place right away (no reload, no flicker)."""
        kind, dbid, item = self.target()
        watched = not watched_state(item)
        if kind == 'tvshow':
            ops.set_show_watched(dbid, watched)
            item['watchedepisodes'] = item.get('episode') if watched else 0
        else:
            ops.set_watched(kind, dbid, watched)
            item['playcount'] = 1 if watched else 0
            if watched:
                item['resume'] = {'position': 0, 'total': 0}
        self.update_item_in_place(kind, item)
        self.fill_buttons()

    def list_item_for(self, kind):
        lst = self.getControl(L_EPISODES if kind == 'episode' else L_DATA)
        pos = self._sel.get('episode', 0) if kind == 'episode' else 0
        return lst.getListItem(pos) if 0 <= pos < lst.size() else None

    def update_item_in_place(self, kind, item, li=None):
        li = li or self.list_item_for(kind)
        if not li:
            return
        rating = li.getProperty('urating')
        set_common(li, item, art=False)
        if rating and not item.get('userrating'):
            li.setProperty('urating', rating)   # keep the Plex rating fetched in the background
        if kind == 'episode':
            li.setProperty('watched', '1' if item.get('playcount') else '')

    def btn_rate(self):
        kind, dbid, item = self.target()
        title = (self.show or {}).get('title', '') if kind == 'episode' else item.get('title', '')
        shown = self.getControl(L_EPISODES if kind == 'episode' else L_DATA).getSelectedItem()
        current = item.get('userrating') or int((shown and shown.getProperty('urating')) or 0)  # Plex rating if Kodi has none
        if ops.rate(kind, dbid, item.get('file'), title, current, self.colors()):
            self.refresh()

    def btn_more(self):
        self.more()

    def navigate(self, kind, dbid):
        if kind == 'tvshow':
            self.push({'page': 'show', 'tvshowid': dbid})

    def more(self):
        kind, dbid, _ = self.target()
        if dbid:
            menu.item_menu(kind, dbid, colors=self.colors(), navigate=self.navigate, on_change=self.refresh, play=self.play)

    def refresh(self):
        """Re-read progress/watched state and update the existing list items (no rebuild = no flicker)."""
        page = self.state['page']
        if page == 'episodes':
            fresh = query_episodes(self.state['tvshowid'], self.state['season'])
            lst = self.getControl(L_EPISODES)
            if [e['episodeid'] for e in fresh] != [e['episodeid'] for e in self.episodes] or lst.size() != len(fresh):
                ep = self.current_episode()
                self.state['episodeid'] = ep and ep['episodeid']
                return self.load_episodes(focus=False)
            self.episodes = fresh
            for i, ep in enumerate(fresh):
                self.update_item_in_place('episode', ep, lst.getListItem(i))
        else:
            kind, dbid, _ = self.target()
            props = MOVIE_PROPS if kind == 'movie' else SHOW_PROPS
            self.item = ops.get(kind, dbid, props) or self.item
            self.update_item_in_place(kind, self.item)
        self.fill_buttons()
        if not self.getFocusId():
            self.focus(L_EPISODES if page == 'episodes' else L_BUTTONS)


def open_details(kind, dbid, hub_logo=None, under=None, on_playback=None, start=None):
    """kind: movie | tvshow | season | episode (Kodi dbtype), dbid: Kodi library id.
    hub_logo: (cropped logo, its source URL) Arctic Fuse shows for the focused item, reused for a seamless start.
    under: background properties of the page underneath when that is not the hub (the library pages).
    on_playback: called when a video starts from the page (a library page underneath must get out of the way).
    start: play at once, True = from the resume point (long press menu); after the video the page is there."""
    if kind == 'movie':
        state = {'page': 'movie', 'movieid': dbid}
    elif kind == 'tvshow':
        state = {'page': 'show', 'tvshowid': dbid}
    elif kind == 'season':
        s = ops.get('season', dbid, ['tvshowid', 'season'])
        state = {'page': 'episodes', 'tvshowid': s['tvshowid'], 'season': s['season'], 'episodeid': None}
    elif kind == 'episode':
        e = ops.get('episode', dbid, ['tvshowid', 'season'])
        state = {'page': 'episodes', 'tvshowid': e['tvshowid'], 'season': e['season'], 'episodeid': dbid}
    else:
        return False
    return open_state(state, hub_logo=hub_logo, under=under, on_playback=on_playback, start=start)


def apply_colors(c):
    # full ARGB on the Home window: $INFO[Window.Property()] inside colordiffuse resolves against the topmost
    # window, so a dialog on top would blank per-window colours
    for name, value in (('c_tl', 'FF' + c.get('topLeft', '000000')), ('c_tr', 'FF' + c.get('topRight', '000000')),
                        ('c_bl', 'B3' + c.get('bottomLeft', '000000'))):
        HOME.setProperty(PREFIX + name, value)


# Arctic Fuse reads its background through $INFO[Window.Property(...)], which resolves against the topmost
# window. With our dialog on top those came back empty, so the hub faded its background out (black) and,
# after closing, slowly in again. Copying them onto the dialog keeps the hub's background untouched.
HUB_PROPERTIES = ('TMDbHelper.ListItem.BlurImage', 'TMDbHelper.ListItem.BlurImage.Original',
                  'TMDbHelper.WidgetContainer', 'TMDbHelper.ListItem.CropImage',
                  'TMDbHelper.ListItem.CropImage.Original', 'Background.HideArtwork')


def hub_properties(hub):
    """The background and logo a hub shows now, as TMDb Helper's properties (HUB_PROPERTIES): the row in use brings its
    own (artwork.py), the window has TMDb Helper's for everything else."""
    window = xbmcgui.Window(hub)
    values = {name: window.getProperty(name) for name in HUB_PROPERTIES}
    row = values['TMDbHelper.WidgetContainer']
    for n in (row, '502', '503', '504') if row == '501' else (row,):     # an empty first row: the hub shows the next one
        def art(name, n=n):
            return xbmc.getInfoLabel(f'Container({n}).ListItem.Art({name})')
        if n and art('plexux_blur'):
            values.update({'TMDbHelper.ListItem.BlurImage': art('plexux_blur'),
                           'TMDbHelper.ListItem.BlurImage.Original': art('fanart'),
                           'TMDbHelper.ListItem.CropImage': art('plexux_logo'),
                           'TMDbHelper.ListItem.CropImage.Original': art('clearlogo')})
            break
    return values


WAITING = threading.Event()        # a page is hidden behind the video and waits to come back
STOP_REQUEST = threading.Event()


def sync_hub(hub, values):
    window = xbmcgui.Window(hub) if hub >= 10000 else None
    for name, value in values.items():
        if not value:
            continue
        if window:
            window.setProperty(name, value)
        HOME.setProperty(name.replace('TMDbHelper.ListItem.', 'TMDbHelper.ListItem.Current.'), value)


def request_stop():
    """Stop key in fullscreen video (keymap -> service). True if a page takes over the stop."""
    if WAITING.is_set():
        STOP_REQUEST.set()
        return True
    try:   # a page of another interpreter (RunScript) waits: it polls the request
        waiting = time.time() - float(HOME.getProperty('plexux_page_waiting') or 0) < 2
    except ValueError:
        waiting = False
    if waiting:
        HOME.setProperty('plexux_stop_request', '1')
    return waiting


def open_state(state, stack=None, focus=None, hub_logo=None, instant=False, under=None, on_playback=None, start=None):
    open_started = time.monotonic()
    log(f'open details {state}')
    prefetch = Prefetch(state)
    # fanart + logo exist before the dialog does, so its first frame matches the hub exactly
    art_kind, art_id = ('tvshow', state['tvshowid']) if 'tvshowid' in state else ('movie', state['movieid'])
    item = ops.get(art_kind, art_id, SHOW_PROPS if art_kind == 'tvshow' else MOVIE_PROPS)
    parts = [('start', open_started), ('title', time.monotonic())]
    art = item.get('art') or {}
    rk = plex.plex_id(item.get('file'))
    colors = plex.cached_metadata(rk).get('UltraBlurColors') or warm.colours(rk) if rk else None
    if colors:
        apply_colors(colors)
    elif rk != HOME.getProperty(PREFIX + 'rk'):
        for name in ('c_tl', 'c_tr', 'c_bl'):
            HOME.clearProperty(PREFIX + name)
    HOME.setProperty(PREFIX + 'rk', rk or '')
    fanart, clearlogo = plain_url(art.get('fanart')), plain_url(art.get('clearlogo'))
    if artwork.missing(artwork.LOGO, clearlogo) or artwork.missing(artwork.BLUR, fanart):
        # a title that is in no row (search, library): made now, usually before the page has faded in
        maker = threading.Thread(target=artwork.make, args=([(artwork.LOGO, clearlogo), (artwork.BLUR, fanart)],), daemon=True)
        maker.start()
        maker.join(0.12)
    HOME.setProperty(PREFIX + 'fanart', fanart)
    HOME.setProperty(PREFIX + 'blur', blur_for(fanart))
    crop, crop_source, hub_art = (*hub_logo, '')[:3] if isinstance(hub_logo, tuple) else ('', '', '')
    if artwork.ready(artwork.LOGO, clearlogo):       # the row brought it, the hub shows this one
        crop, crop_source = artwork.ready(artwork.LOGO, clearlogo), clearlogo
    # the hub's cropped logo only if it really is this title's logo (it lags when the focus moves fast)
    logo = crop if crop and clearlogo and crop_source == clearlogo else clearlogo
    HOME.setProperty(PREFIX + 'logo', logo)
    parts.append(('artwork', time.monotonic()))
    hub = xbmcgui.getCurrentWindowId()
    win = Details(XML, ADDON.getAddonInfo('path'), 'default', '1080i', state=state, stack=stack, focus=focus,
                  initial_item=item, open_started=open_started, prefetch=prefetch)
    below = under or {name: xbmcgui.Window(hub).getProperty(name) for name in HUB_PROPERTIES}
    for name in HUB_PROPERTIES:
        if below.get(name):
            win.setProperty(name, below[name])
    win.on_playback, win.start_at_once = on_playback, start
    # the logo morphs out of the hub's own logo only when the page opens from a hub (Recommended)
    # the logo morphs only when the hub really shows this title's logo (TMDb Helper's crop can still be the
    # previous title's, and titles without a logo show text on the hub): otherwise it fades like the rest
    # the title morphs only when the hub really shows it: this title's own (cropped) logo - TMDb Helper's crop
    # can still be the previous title's - or, without a clearlogo, the title as text
    from_hub = not under and isinstance(hub_logo, tuple)
    text_title = from_hub and not clearlogo
    win.setProperty('textmorph', '1' if text_title else '')
    win.setProperty('morph', '1' if text_title or (from_hub and clearlogo and (not crop or crop_source == clearlogo)) else '')
    # the hub shows this title's artwork: it stays, the page draws none (build_xml.py: STILL)
    # below: the property that makes the layer under the page fade out what lies on its artwork (build_still.py)
    win.below = 'plexux_page' if from_hub else 'plexux_over' if (under or {}).get('fades') else ''
    shown = hub_art if from_hub else (under or {}).get('TMDbHelper.ListItem.BlurImage')
    still = bool(win.below and not instant and shown and shown == HOME.getProperty(PREFIX + 'blur'))
    win.hub_fanart = fanart if still else None
    win.setProperty('still', '1' if still else '')
    HOME.setProperty(PREFIX + 'still', {'plexux_page': '1', 'plexux_over': '2'}[win.below] if still else '')
    HOME.setProperty(PREFIX + 'morph', win.getProperty('morph'))
    hub_n = hub - 10000 if hub > 11000 else hub
    win.setProperty('morphshift', '1' if HOME.getProperty(f'plexux_tabs_{hub_n}') else '')
    # TMDb Helper lags behind fast navigation and pauses while our dialog is on top, so the hub may still
    # show another title's art. Give the hub (and the dialog it reads through) this title's art: the
    # background under the page is right, and after closing nothing reloads or overlaps.
    win.hub_sync = (hub, {'TMDbHelper.ListItem.BlurImage.Original': fanart,
                          'TMDbHelper.ListItem.BlurImage': HOME.getProperty(PREFIX + 'blur'),
                          'TMDbHelper.ListItem.CropImage': logo,
                          'TMDbHelper.ListItem.CropImage.Original': clearlogo})
    for name, value in win.hub_sync[1].items():
        if value:
            win.setProperty(name, value)
    sync_hub(*win.hub_sync)
    # around playback: no fades (the player's own black transition must not show through)
    win.setProperty('instant', '1' if instant else '')
    win.reshow_after_playback, win.hidden = False, ''
    win.parts = [*parts, ('hub', time.monotonic())]
    with page_open():   # also while hidden behind the video: PKC's skin reload after the stop waits for it
        win.doModal()
        mon = xbmc.Monitor()
        while win.reshow_after_playback and not mon.abortRequested():
            win.reshow_after_playback = False
            hidden, win.hidden = win.hidden, ''
            win.setProperty('still', '')         # a video may be running underneath
            HOME.clearProperty(PREFIX + 'still')
            if hidden == 'page':                 # the page on top was there for the video and is closed now
                win.doModal()
                continue
            if hidden == 'video':
                end = time.monotonic() + 15
                while time.monotonic() < end and not xbmc.getCondVisibility('Window.IsActive(fullscreenvideo)'):
                    if mon.waitForAbort(0.1):
                        break
            STOP_REQUEST.clear()
            WAITING.set()
            # wait until the user presses Stop (service -> request_stop, reacts at once) or the video ends by
            # itself; the condition takes Kodi's GUI lock, so only 4x a second during the whole film
            # (while the next episode starts out of the running one the fullscreen video can close for a moment)
            while ((xbmc.getCondVisibility('Window.IsActive(fullscreenvideo)') or player.switching())
                   and not STOP_REQUEST.wait(0.25) and not mon.abortRequested()):
                HOME.setProperty('plexux_page_waiting', str(time.time()))
                if HOME.getProperty('plexux_stop_request'):
                    STOP_REQUEST.set()
            WAITING.clear()
            HOME.clearProperty('plexux_page_waiting')
            HOME.clearProperty('plexux_stop_request')
            if mon.abortRequested():
                # the add-on is being stopped (update, Kodi exit): a window opened now is killed with the
                # interpreter and hung Kodi (2026-10-21 23:48, service restarted under a running video)
                break
            # the waiting screen belongs to the start only: never show it again when the page comes back
            win._pending = None
            win.setProperty('starting', '')
            win.setProperty('reveal', '')
            # closing screen: after Stop it fades in over the running video and the player stops behind it; when
            # the video ended by itself it is there at once. The page waits underneath until the display is back.
            # the picture was left some other way (Home key) and the video still runs: it ends as well, never plays on
            # behind the menus
            stop_key = STOP_REQUEST.is_set() or (not mon.waitForAbort(0.2) and xbmc.Player().isPlayingVideo()
                                                 and not xbmc.getCondVisibility('Window.IsActive(fullscreenvideo)'))
            win.setProperty('instant', '1')
            win.setProperty('fromvideo', '')
            win.setProperty('covered', '' if stop_key else '1')
            win.setProperty('dark', '')
            HOME.setProperty('plexux_waiting', '1')
            win.setProperty('ending', '1')
            HOME.clearProperty(player.IN_PLACE)
            threading.Thread(target=win.finish_ending, args=(stop_key,), daemon=True).start()
            win.doModal()
    if still:
        for name in (win.below, win.below + '_back', *(['plexux_title_away'] if from_hub else [])):
            HOME.clearProperty(name)
    del win
    return True
