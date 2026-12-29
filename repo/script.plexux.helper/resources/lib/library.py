"""Plex library pages for the Arctic Fuse hubs: Recommended | Library | Collections | Categories.

'Recommended' is the Arctic Fuse hub itself (it gets the same tab bar through a small skin patch).
The other tabs are one dialog on top of the hub (script-plexux-library.xml) that reuses Arctic Fuse's
background and poster layout. Plex is the source of truth for everything Plex-specific: which filters
and sorts exist (with their localised names), filter values, collections, genres. The grids themselves
are Kodi's own library listings (fast, live watched state), narrowed to what Plex returns:
- large results through the matching Kodi field (genre, content rating, unwatched, ...),
- everything else exactly by Plex id.
"""
import collections
import colorsys
import contextlib
import json
import os
import random
import re
import threading
import time
import urllib.parse

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

from resources.lib import artwork
from resources.lib import pages
from resources.lib import plex
from resources.lib import sets
from resources.lib import setup
from resources.lib import store
from resources.lib import texts
from resources.lib import widgets
from resources.lib.details import HUB_PROPERTIES, hub_properties   # Arctic Fuse's background properties
from resources.lib import strings as S
from resources.lib.actions import jsonrpc, log, page_open

ADDON = xbmcaddon.Addon('script.plexux.helper')
XML = 'script-plexux-library.xml'
HOME = xbmcgui.Window(10000)

TAB_IDS = {101: 'recommended', 102: 'library', 103: 'collections', 104: 'categories'}
TAB_BY_NAME = {v: k for k, v in TAB_IDS.items()}
TAB_LABELS = (('t_rec', S.RECOMMENDED), ('t_lib', S.LIBRARY), ('t_col', S.COLLECTIONS), ('t_cat', S.CATEGORIES))
G_TABS, G_BAR, B_FILTER, B_TYPE, B_SORT, B_PLAY, B_SHUFFLE = 100, 200, 201, 202, 203, 205, 206
L_GRID, L_COLLECTIONS, L_CATEGORIES, L_LETTERS = 500, 510, 520, 600
ACTION_MENU = 215         # 'Red': what the menu key arrives as (actions.on_menu)
L_FIRST = 505           # the first titles of the last time, until Kodi has read the whole library (0.7 s for 2600 films)
L_DROPDOWN, G_DROPDOWN, I_DROPDOWN = 700, 710, 711
LETTERS = '#ABCDEFGHIJKLMNOPQRSTUVWXYZ'
COLS = 6
ID_LIMIT = 400               # Plex results up to this size are matched exactly by id
START_LIMIT = 200            # up to this size the first titles are sorted here (start_of)
ARTICLE = re.compile(r'^(the|an?) ')          # Kodi leaves them out as well when it sorts
DD_ROW, DD_ROWS = 60, 12
# TMDb Helper's blurred backgrounds: since 6.22 (2026-11) in Kodi's temp folder, before in its add-on data. Looking
# only in the old place found nothing after the update: every page asked TMDb Helper again (a new interpreter)
# and still showed no blur.

KODI_TYPES = {'movie': (1, 'movies'), 'show': (2, 'tvshows')}
# Plex sort -> Kodi sort method
SORTS = {'titleSort': 'sorttitle', 'originallyAvailableAt': 'year', 'rating': 'rating',
         'audienceRating': 'rating', 'duration': 'time', 'addedAt': 'dateadded', 'lastViewedAt': 'lastplayed',
         'mediaHeight': 'videoresolution', 'episode.addedAt': 'dateadded', 'random': 'random'}
# Plex filters Kodi's library knows as well; only used when the result is too large to match by id
NATIVE = {'genre': 'genre', 'contentRating': 'mpaarating', 'year': 'year', 'director': 'director',
          'actor': 'actor', 'writer': 'writers', 'country': 'country', 'studio': 'studio'}
# watch state changes all the time: always Kodi's own (identical counts to Plex, verified)
LIVE = {'unwatched': ('playcount', 'is', ['0']), 'unwatchedLeaves': ('playcount', 'is', ['0']),
        'inProgress': ('inprogress', 'true', [])}
HIDDEN_FILTERS = {'location', 'unmatched'}

ACTIVE = None                # the open Library dialog (service messages go there)
_sections, _meta, _categories = {}, {}, {}


def info(label):
    return xbmc.getInfoLabel(label)


# ---------------------------------------------------------------- Plex sections <-> Arctic Fuse hubs
def sections():
    if not _sections:
        for d in plex.request('/library/sections')['MediaContainer'].get('Directory', []):
            _sections[str(d['key'])] = {'key': str(d['key']), 'title': d['title'], 'type': d['type']}
    return _sections


def rows_sections():
    """Arctic Fuse hub (1101, 1102, ...) -> Plex section key most of its rows come from."""
    result = {}
    for hub in range(1101, 1111):
        path = f'{setup.nodes()}skinvariables-shortcut-{hub}widgets.json'
        try:
            with open(path, encoding='utf-8') as f:
                text = f.read()
        except OSError:
            continue
        keys = collections.Counter(a or b for a, b in re.findall(r'Plex-(\d+)|(?:sections(?:%2F|/)|section=)(\d+)', text))
        for key, _ in keys.most_common():
            if sections().get(key, {}).get('type') in KODI_TYPES:
                result[hub] = key
                break
    return result


def hub_sections():
    """Arctic Fuse hub -> Plex section key: what was chosen in the settings (pages.py), otherwise by the rows."""
    result = rows_sections()
    for hub, key in pages.chosen().items():
        result.pop(int(hub), None)
        if sections().get(key, {}).get('type') in KODI_TYPES:
            result[int(hub)] = key
    return result


def publish_tabs():
    """Tell the patched Arctic Fuse hubs which of them get the Plex tab bar, with localised labels."""
    hubs = hub_sections()
    for hub in range(1101, 1111):
        HOME.setProperty(f'plexux_tabs_{hub}', hubs.get(hub, ''))
    for prop, sid in TAB_LABELS:
        HOME.setProperty('plexux_' + prop, S.get(sid))
    log(f'library tabs for hubs {hubs}')
    return hubs


def publish_tabs_when_ready():
    mon = xbmc.Monitor()
    while not mon.abortRequested():
        try:
            publish_tabs()
            return
        except Exception as exc:   # Plex server not reachable yet (boot): try again
            log(f'library tabs: {exc!r}', xbmc.LOGWARNING)
        if mon.waitForAbort(30):
            return


def section_meta(key):
    """Plex's own filter/sort definitions of a section (localised titles), per type."""
    if key not in _meta:
        mc = plex.request(f'/library/sections/{key}/all', includeMeta=1, **{'X-Plex-Container-Start': 0,
                                                                            'X-Plex-Container-Size': 0})['MediaContainer']
        types = {}
        for t in mc.get('Meta', {}).get('Type', []):
            if t.get('type') in KODI_TYPES:
                types[t['type']] = {'type': t['type'], 'plex_type': KODI_TYPES[t['type']][0],
                                    'kodi': KODI_TYPES[t['type']][1], 'title': t.get('title', ''),
                                    'filters': [f for f in t.get('Filter', []) if f['filter'] not in HIDDEN_FILTERS],
                                    'sorts': [s for s in t.get('Sort', []) if s['key'] in SORTS]}
        _meta[key] = types
    return _meta[key]


# The hub's artwork stands still under a page that opens (build_still.py)
@contextlib.contextmanager
def stand_still(win, shown):
    """Around doModal() of a page that opens on a hub. shown: hub_properties() - what the page would draw first."""
    still = bool(shown.get('TMDbHelper.ListItem.BlurImage'))
    win.setProperty('still', '1' if still else '')
    HOME.setProperty('plexux_l_still', '1' if still else '')
    try:
        yield
    finally:
        for name in ('plexux_l_still', 'plexux_page', 'plexux_page_back', 'plexux_l_tabs'):
            HOME.clearProperty(name)
        win.setProperty('tabsoff', '1')


def appear(win, on_hub=True):
    """The page is filled: now it comes and what lies on the hub goes, in one crossfade and without an empty moment."""
    win.setProperty('ready', '1')
    if on_hub and HOME.getProperty('plexux_l_still'):
        HOME.setProperty('plexux_page', '1')


def stop_still(win):
    """The page comes back after a video: it needs a picture of its own."""
    win.setProperty('still', '')
    HOME.clearProperty('plexux_l_still')


def bring_back():
    """The page closes: posters and texts of the hub come back under it."""
    if HOME.getProperty('plexux_l_still'):
        HOME.setProperty('plexux_page_back', '1')
        HOME.clearProperty('plexux_page')


def prepare(section):
    """What the library pages ask the server first, asked while nothing else happens."""
    sections()
    section_meta(section)
    sets.of_section(section)


# ---------------------------------------------------------------- artwork helpers
def blur_path(url):
    """The blurred background for an image, if it is made already (artwork.py)."""
    return artwork.ready(artwork.BLUR, url)


def vivid(hex_color, alpha='E6'):
    """Plex's UltraBlur colours are dark and muted: lift them to a clear tile colour of the same hue."""
    try:
        r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except (TypeError, ValueError):
        return alpha + '3A3A8C'
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    r, g, b = colorsys.hsv_to_rgb(h, max(s, 0.62), min(max(v, 0.62), 0.78))
    return alpha + ''.join(f'{int(c * 255):02X}' for c in (r, g, b))


def letter_rank(ch):
    ch = (ch or '').upper()[:1]
    return LETTERS.index(ch) if ch and ch in LETTERS[1:] else 0


class First:
    """[kind, ids] of the first titles of every listing shown so far, by path and order."""
    PATH = 'special://profile/addon_data/script.plexux.helper/library_first.json'
    KEEP = 60

    def __init__(self):
        self.known = None

    def load(self):
        if self.known is None:
            try:
                with open(xbmcvfs.translatePath(self.PATH), encoding='utf-8') as f:
                    self.known = json.load(f)
            except (OSError, ValueError):
                self.known = {}
        return self.known

    def keep(self, key, kind, ids):
        known = self.load()
        if known.get(key) == [kind, ids] or not ids:
            return
        known.pop(key, None)
        known[key] = [kind, ids]
        while len(known) > self.KEEP:
            del known[next(iter(known))]
        path = xbmcvfs.translatePath(self.PATH)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(known, f)
        os.replace(path + '.tmp', path)


FIRST, FIRST_TITLES = First(), 21       # three rows


# ---------------------------------------------------------------- the dialog
class Library(xbmcgui.WindowXMLDialog):
    def __init__(self, *args, **kwargs):
        self.section = kwargs['section']
        self.hub = kwargs['hub']
        self.tab = kwargs.get('tab', 'library')
        self.collection = kwargs.get('collection')      # only this one, opened from a film (no tabs)
        self.on_playback, self.on_close = kwargs.get('on_playback'), kwargs.get('on_close')
        self.exit_to = 'recommended'
        self.reopen = False
        self.stack = []              # pushed pages (collection, category) for Back
        self.view = None
        self.opened = kwargs.get('opened') or time.monotonic()
        self.first = []              # Kodi ids shown until its listing is there
        self.lib_view = None         # the Library tab's filter/sort survive tab switches
        self.collections = []
        self.categories = []
        self._pushed_from = None
        self.dd = None               # open dropdown: {'kind', 'items', 'button'}
        self._stop = threading.Event()
        self._tab_focus = None
        self._bg = {'url': None, 'at': 0, 'pending': None}
        self._loading_since = 0
        self._reset_pos = False
        self._arriving = False

    # ---------------- lifecycle
    def onInit(self):
        self.setProperty('own_menu', '1')
        if getattr(self, '_ready', False):      # shown again after playback from a detail page
            self.setProperty('tabsoff', '')
            if not self.collection:
                HOME.setProperty('plexux_l_tabs', '1')
            threading.Timer(0.5, lambda: self.setProperty('instant', '')).start()
            if self._stop.is_set():
                self._stop.clear()
                threading.Thread(target=self._watch, daemon=True).start()
            return
        self._ready, shown = True, time.monotonic()
        sec = sections()[self.section]
        self.meta = section_meta(self.section)
        self.kind = sec['type']
        self.type_meta = self.meta[self.kind]
        self.getControl(L_LETTERS).addItems([xbmcgui.ListItem(c, offscreen=True) for c in LETTERS])
        self.lib_view = {'page': 'grid', 'header': '', 'filter': None, 'ids': None,
                         'sort': ('titleSort', False), 'type': self.kind}
        if self.collection:
            self.show_collection(self.collection)
            self._want_grid = True
        else:
            self.show_tab(self.tab)
            self.setFocusId(TAB_BY_NAME[self.tab])
        appear(self, not self.collection)
        if not self.collection:
            self.take_tabs()
        now = time.monotonic()
        log(f'library ready in {(now - self.opened) * 1000:.0f} ms (window {(shown - self.opened) * 1000:.0f})')
        threading.Thread(target=self._watch, daemon=True).start()

    def prepare(self):
        """Before the window opens: the tabs stand where the hub's are and must be there in the first frame."""
        for prop, sid in TAB_LABELS:
            self.setProperty(prop, S.get(sid))
        self.setProperty('l_by', S.get(S.BY))
        self.setProperty('g_play', '')
        self.setProperty('g_shuffle', '')
        self.setProperty('gridid', str(L_GRID))
        self._arriving = not self.collection
        self.set_tab_style(self.tab)
        if self.collection:
            self.setProperty('header', self.collection['title'])

    def close(self):
        self._stop.set()
        if not self.collection:
            # the hub's tabs take over once they are there, with its posters. Under a picture of this page they are only
            # there when the page is gone (stand_still)
            if HOME.getProperty('plexux_l_still') and self.getProperty('still') == '1':
                threading.Timer(0.1, self.give_tabs_back).start()
            bring_back()
        super().close()

    def take_tabs(self):
        """The hub's tabs go in the moment ours come. Both at once made the names flicker brighter."""
        for _ in range(10):                       # the focus comes with Kodi's next frame
            if self.getFocusId() == TAB_BY_NAME[self.tab]:
                break
            xbmc.sleep(10)
        self._arriving = False
        HOME.setProperty('plexux_l_tabs', '1')
        self.set_tab_style(self.tab)

    def give_tabs_back(self):
        HOME.clearProperty('plexux_l_tabs')
        self.setProperty('tabsoff', '1')

    def close_to(self, where):
        self.exit_to = where
        # the tabs stay on the screen while the page closes and look like the hub's, which follow
        if where == 'recommended':
            self.setFocusId(TAB_BY_NAME[where])
        self.set_tab_style('recommended')
        # put the hub's focus where we are going before it shows again (a dialog is on top, so this
        # targets the hub window directly): no flash of the Library tab still focused on the hub
        try:
            xbmcgui.Window(self.hub).setFocusId(300 if where == 'sidebar' else 9001)
        except Exception:
            pass
        self.close()

    # ---------------- polling: Kodi has no reliable selection callbacks
    def _watch(self):
        mon = xbmc.Monitor()
        while not self._stop.is_set() and not mon.abortRequested():
            try:
                self._tick()
            except Exception as exc:
                log(f'library watch: {exc!r}', xbmc.LOGWARNING)
            mon.waitForAbort(0.08)
        if mon.abortRequested():
            self.close()

    def _tick(self):
        fid = self.getFocusId()
        page = self.getProperty('page')
        grid = {'grid': L_GRID, 'collections': L_COLLECTIONS, 'categories': L_CATEGORIES}.get(page, L_GRID)
        pos = int(info(f'Container({grid}).CurrentItem') or 0)
        cols = 4 if grid == L_CATEGORIES else COLS
        scrolled = fid in (grid, L_LETTERS) and pos > cols
        if (self.getProperty('scrolled') == '1') != scrolled:
            self.setProperty('scrolled', '1' if scrolled else '')

        # current letter (alphabet bar)
        if self.getProperty('letters') == '1':
            ch = info(f'Container({grid}).ListItem.SortLetter') if grid == L_GRID else self._python_letter(grid)
            letter = LETTERS[letter_rank(ch)] if ch else ''
            if self.getProperty('letter') != letter:
                self.setProperty('letter', letter)

        # loading / empty state of Kodi's listing
        if page == 'grid' and self.getProperty('loading') == '1':
            if not xbmc.getCondVisibility(f'Container({L_GRID}).IsUpdating') and time.time() - self._loading_since > 0.25:
                n = int(info(f'Container({L_GRID}).NumItems') or 0)
                if not n and time.time() - self._loading_since < (8 if self.getProperty('first') == '1' else 1):
                    return           # a busy box: Kodi has not even begun to load, that is not an empty listing
                self.hide_first()
                self.setProperty('loading', '')
                self.setProperty('empty', '' if n else S.get(S.NOTHING_HERE))
                if n and getattr(self, '_want_grid', False):
                    self._want_grid = False
                    self.setFocusId(L_GRID)
                if self._reset_pos:     # a new listing starts at its first title
                    self._reset_pos = False
                    if int(info(f'Container({L_GRID}).CurrentItem') or 1) > 1:
                        keep = self.getFocusId()
                        xbmc.executebuiltin(f'SetFocus({L_GRID},0,absolute)')
                        if keep != L_GRID:
                            xbmc.executebuiltin(f'SetFocus({keep})')

        # background follows the focused item, like on the hub
        self._update_background(grid)

    def _python_letter(self, grid):
        if grid != L_COLLECTIONS or not self.collections:
            return ''
        pos = self.getControl(L_COLLECTIONS).getSelectedPosition()
        return self.collections[pos]['sort'][:1] if 0 <= pos < len(self.collections) else ''

    def _update_background(self, grid):
        url = info(f'Container({grid}).ListItem.Art(fanart)')
        bg = self._bg
        if url and url != bg['url']:
            bg['url'], bg['at'] = url, time.time()
        if bg['url'] and bg['at'] and time.time() - bg['at'] > 0.3:
            bg['at'] = 0
            if bg['url'] != self.getProperty('TMDbHelper.ListItem.BlurImage.Original'):
                blur = blur_path(bg['url'])
                self.setProperty('TMDbHelper.ListItem.BlurImage.Original', bg['url'])
                if blur:
                    self.setProperty('TMDbHelper.ListItem.BlurImage', blur)
                    self.setProperty('still', '')      # from now on another picture than the hub's
                    bg['pending'] = None
                else:
                    bg['pending'] = bg['url'], time.time() + 3
                    threading.Thread(target=artwork.make, args=([(artwork.BLUR, bg['url'])],), daemon=True).start()
        if bg['pending']:
            url, until = bg['pending']
            blur = blur_path(url)
            if blur or time.time() > until:
                bg['pending'] = None
                if blur and url == self.getProperty('TMDbHelper.ListItem.BlurImage.Original'):
                    self.setProperty('TMDbHelper.ListItem.BlurImage', blur)
                    self.setProperty('still', '')

    # ---------------- tabs / pages
    def set_tab_style(self, tab):
        """Until the page has its first focus, its tabs are clear and the hub's show through: Kodi draws a button that
        opens in focus without its text once (the text scrolls in a button that has no width yet)."""
        for cid, name in TAB_IDS.items():
            active = name == tab
            self.setProperty(f'tabcolor{cid}', '00FFFFFF' if self._arriving else 'FFFFFFFF' if active else 'B3FFFFFF')
            self.setProperty(f'tabbg{cid}', 'plexux_tab_active.png' if active and not self._arriving else '')

    def show_tab(self, tab):
        if tab == 'recommended':
            return self.close_to('recommended')
        self.tab = tab
        self.stack = []
        self.set_tab_style(tab)
        self.close_dropdown(refocus=False)
        if tab == 'library':
            self.show_view(self.lib_view, reset=False)
        elif tab == 'collections':
            self.show_collections()
        else:
            self.show_categories()

    def back(self):
        """From a collection / category back to the collections / categories page."""
        self.stack.pop()
        self.view = None
        page = self._pushed_from
        self.set_page(page)
        self.setProperty('letters', '1' if page == 'collections' else '')
        self.setFocusId(L_COLLECTIONS if page == 'collections' else L_CATEGORIES)

    def set_page(self, page, header=''):
        self.setProperty('header', header)
        self.setProperty('page', page)
        self.setProperty('scrolled', '')
        self.setProperty('empty', '')
        self.setProperty('loading', '')

    def show_view(self, view, reset=True):
        """A grid of Kodi library items: the Library tab, a collection, or a category."""
        self.view = view
        if not view.get('header'):
            self.lib_view = view
        meta = self.meta[view['type']]
        f = view.get('filter')
        in_collection = view.get('ids') is not None
        self.setProperty('f_filter', '' if in_collection else (f['label'] if f else S.get(S.ALL)))
        self.setProperty('f_type', '' if in_collection else meta['title'])
        key, desc = view['sort']
        sort = next((s for s in meta['sorts'] if s['key'] == key), None)
        self.setProperty('f_sort', sort['title'] if sort else '')
        self.setProperty('noun', meta['title'])
        self.setProperty('sortby', SORTS.get(key, 'sorttitle'))
        self.setProperty('sortorder', 'descending' if desc else 'ascending')
        self.set_page('grid', view.get('header', ''))
        self.setProperty('letters', '1' if key == 'titleSort' else '')
        self.setProperty('loading', '1')
        self._loading_since = time.time()
        self._reset_pos = reset
        path = view.get('path') or self.build_path(view, meta)
        if path != self.getProperty('path'):
            self.show_first(path, view.get('start'))
            self.setProperty('path', path)

    def prepared(self, view):
        """Everything about a collection or category that takes time, asked for while the page before it still fades away."""
        view['path'] = self.build_path(view, self.meta[view['type']])
        view['start'] = self.start_of(view)
        return view

    def start_of(self, view):
        """[kind, ids] of the first titles in the order Kodi will put them in: a page that opens for the first time is not
        in FIRST yet and stayed empty until Kodi had read it (0.4 s)."""
        key, desc = view['sort']
        if key not in ('titleSort', 'originallyAvailableAt') or not 0 < len(view.get('found') or ()) <= START_LIMIT:
            return None
        with store.connect() as db:
            items = [i for i in store.by_plex_ids(db, view['found']) if i['type'] in (store.MOVIE, store.SHOW)]
        items.sort(key=lambda i: ('' if key == 'titleSort' else i['premiered'][:4], ARTICLE.sub('', i['sort'].lower())), reverse=desc)
        return [items[0]['type'], [i['id'] for i in items[:FIRST_TITLES]]] if items else None

    # ---------------- first titles
    def _first_key(self):
        return f"{self.getProperty('path')} {self.getProperty('sortby')} {self.getProperty('sortorder')}"

    def show_first(self, path, start=None):
        """The titles this listing started with the last time are there at once, Kodi's own listing follows."""
        self.setProperty('first', '')
        known = FIRST.load().get(f"{path} {self.getProperty('sortby')} {self.getProperty('sortorder')}") or start
        if not known:
            return
        kind, ids = known
        with store.connect() as db:
            found = store.by_ids(db, kind, ids)
            items = store.add_art(db, [found[i] for i in ids if i in found])
        self.first = [i['id'] for i in items]
        control = self.getControl(L_FIRST)
        control.reset()
        control.addItems([widgets.list_item(i)[1] for i in items])
        self.setProperty('first', '1')

    def hide_first(self):
        """Kodi's listing is there: it takes over at the same place."""
        labels = [f'Container({L_GRID}).ListItemAbsolute({i}).DBID' for i in range(FIRST_TITLES)]
        answer = jsonrpc('XBMC.GetInfoLabels', labels=labels)       # sorted by name, not as asked
        ids = [int(answer[label]) for label in labels if (answer.get(label) or '').isdigit()]
        if self.getProperty('first') == '1':
            if self.getFocusId() == L_FIRST:
                place = max(self.getControl(L_FIRST).getSelectedPosition(), 0)
                xbmc.executebuiltin(f'SetFocus({L_GRID},{place},absolute)')
                self._reset_pos = False
            self.setProperty('first', '')
        FIRST.keep(self._first_key(), store.MOVIE if self.view['type'] == 'movie' else store.SHOW, ids)

    def build_path(self, view, meta):
        typ = meta['kodi']
        rules = [{'field': 'tag', 'operator': 'is', 'value': [sections()[self.section]['title']]}]
        f = view.get('filter')
        view['found'] = view.get('ids')
        if view.get('ids') is not None:
            rules.append(self.id_rule(view['ids'], typ))
        elif f:
            if f['filter'] in LIVE:
                field, op, value = LIVE[f['filter']]
                rules.append({'field': field, 'operator': op, 'value': value})
            else:
                ids = view['found'] = self.plex_ids(meta, f)
                if ids is not None:
                    rules.append(self.id_rule(ids, typ))
                elif f['filter'] == 'decade':
                    start = int(f['value'])
                    rules += [{'field': 'year', 'operator': 'greaterthan', 'value': [str(start - 1)]},
                              {'field': 'year', 'operator': 'lessthan', 'value': [str(start + 10)]}]
                else:
                    value = f['value'] if f['filter'] == 'year' else f['label']
                    rules.append({'field': NATIVE[f['filter']], 'operator': 'is', 'value': [value]})
        xsp = {'rules': {'and': rules}, 'type': typ}
        return f'videodb://{typ}/titles/?xsp=' + urllib.parse.quote(json.dumps(xsp, separators=(',', ':')))

    @staticmethod
    def id_rule(ids, typ):
        if typ == 'movies':   # PKC movie files: plugin://...movies/?mode=play&plex_id=<id>&...
            return {'field': 'filename', 'operator': 'contains', 'value': [f'plex_id={k}&' for k in ids] or ['plex_id=0&']}
        # PKC show folders: plugin://plugin.video.plexkodiconnect.tvshows/<id>/
        return {'field': 'path', 'operator': 'contains', 'value': [f'.tvshows/{k}/' for k in ids] or ['.tvshows/0/']}

    def plex_ids(self, meta, f):
        """Plex ids of a filter result, or None when it is large and Kodi can filter the same itself."""
        path = f'/library/sections/{self.section}/all'
        params = {'type': meta['plex_type'], f['filter']: urllib.parse.unquote(str(f['value']))}
        native = f['filter'] in NATIVE or f['filter'] == 'decade'
        if native:
            total = plex.request(path, **params, **{'X-Plex-Container-Start': 0, 'X-Plex-Container-Size': 0})
            if int(total['MediaContainer'].get('totalSize') or 0) > ID_LIMIT:
                return None
        mc = plex.request(path, timeout=20, excludeElements='Genre,Country,Director,Writer,Role,Producer,Collection,Label,Guid,Image,Media,Field',
                          excludeFields='summary,tagline', **params)['MediaContainer']
        return [m['ratingKey'] for m in mc.get('Metadata', [])]

    # ---------------- collections
    def show_collections(self):
        self.set_page('collections')
        self.setProperty('letters', '1')
        self.view = None
        if not self.collections:
            self.setProperty('loading', '1')
            try:
                self.collections = sets.of_section(self.section)
            except Exception as exc:
                log(f'collections: {exc!r}', xbmc.LOGWARNING)
                self.collections = []
            noun, lis = self.type_meta['title'], []
            for c in self.collections:
                li = xbmcgui.ListItem(c['title'], offscreen=True)
                poster = plex.image_url(c['thumb'], 480, 720)
                li.setArt({'poster': poster, 'thumb': poster, 'fanart': plex.image_url(c['art'])})
                li.setProperty('sub', f"{c['count']} {noun}")
                lis.append(li)
            ctrl = self.getControl(L_COLLECTIONS)
            ctrl.reset()
            ctrl.addItems(lis)
            self.setProperty('loading', '')
            self.setProperty('empty', '' if lis else S.get(S.NOTHING_HERE))

    def open_page(self, page, view):
        """A collection or category over the page it is on; Back returns there."""
        ready = {}

        def show():
            self._pushed_from = page
            self.stack.append(None)
            self.show_view(ready)
            self.focus_grid()
        self.swap(show, head=True, ahead=lambda: ready.update(self.prepared(view())))

    def focus_grid(self):
        self.setFocusId(L_FIRST if self.getProperty('first') == '1' else L_GRID)

    def show_collection(self, c):
        self.show_view(self.prepared(self.collection_view(c)))
        self.focus_grid()

    def collection_view(self, c):
        try:
            ids = sets.members(c['rk'])
        except Exception as exc:
            log(f'collection {c["rk"]}: {exc!r}', xbmc.LOGWARNING)
            ids = []
        # Plex collection order: release date (0), title (1), custom (2, not available in Kodi: by year)
        sort = ('titleSort', False) if str(c.get('sort_mode')) == '1' else ('originallyAvailableAt', False)
        return {'page': 'grid', 'header': c['title'], 'filter': None, 'ids': ids, 'sort': sort, 'type': self.kind}

    # ---------------- categories
    def show_categories(self):
        self.set_page('categories')
        self.setProperty('letters', '')
        self.view = None
        cached = _categories.get(self.section)
        if cached and time.time() - cached[0] < 3600:
            return self.fill_categories(cached[1])
        self.setProperty('loading', '1')
        threading.Thread(target=self._load_categories, daemon=True).start()

    def _load_categories(self):
        try:
            cats = build_categories(self.section, self.type_meta)
            _categories[self.section] = (time.time(), cats)
        except Exception as exc:
            log(f'categories: {exc!r}', xbmc.LOGWARNING)
            cats = []
        if self.getProperty('page') == 'categories':
            self.fill_categories(cats)
        self.setProperty('loading', '')

    def fill_categories(self, cats):
        lis, cats = [], texts.genres(cats)
        for c in cats:
            li = xbmcgui.ListItem(c['title'], offscreen=True)
            li.setArt({'fanart': c['art'], 'thumb': c['art']})
            li.setProperty('tint', c['tint'])
            li.setProperty('sub', f"{c['count']} {self.type_meta['title']}")
            li.setProperty('key', c['key'])
            lis.append(li)
        self.categories = cats
        ctrl = self.getControl(L_CATEGORIES)
        ctrl.reset()
        ctrl.addItems(lis)
        self.setProperty('empty', '' if lis else S.get(S.NOTHING_HERE))

    def category_view(self, c):
        """Like Plex: the library, filtered by the genre."""
        return {'page': 'grid', 'header': c['title'], 'ids': None, 'sort': ('titleSort', False), 'type': self.kind,
                'filter': {'filter': 'genre', 'value': c['key'], 'label': c['title']}}

    # ---------------- input
    def onAction(self, action):
        aid = action.getId()
        if aid in (xbmcgui.ACTION_NAV_BACK, xbmcgui.ACTION_PREVIOUS_MENU):
            if self.dd:
                return self.dd_back()
            if aid == xbmcgui.ACTION_PREVIOUS_MENU:
                return self.close_to('recommended')
            if self.stack:
                return self.swap(self.back, head=True)
            if self.collection:
                if self.on_close:
                    self.on_close()
                return self.close()
            fid = self.getFocusId()
            if fid not in TAB_IDS:     # like Plex: Back goes up to the tabs first
                self.setProperty('scrolled', '')
                return self.setFocusId(TAB_BY_NAME[self.tab])
            return self.close_to('recommended')
        if aid == xbmcgui.ACTION_SELECT_ITEM and self.getFocusId() == L_GRID:
            # Kodi's own listing handles the click itself (it tries to open the Videos window, which a
            # modal dialog refuses) and never calls onClick: open the Plex detail page from here
            return self.onClick(L_GRID)
        if aid == ACTION_MENU:
            title = self.focused_title()
            if title:
                from resources.lib import menu
                menu.item_menu(*title, open_page=self.open_details)

    def focused_title(self):
        """(Kodi type, id) of the poster in focus, None anywhere else."""
        focus = self.getFocusId()
        if focus == L_FIRST:
            place = self.getControl(L_FIRST).getSelectedPosition()
            if 0 <= place < len(self.first):
                return 'movie' if self.view['type'] == 'movie' else 'tvshow', self.first[place]
        elif focus == L_GRID:
            dbtype, dbid = info(f'Container({L_GRID}).ListItem.DBTYPE'), info(f'Container({L_GRID}).ListItem.DBID')
            if dbtype in ('movie', 'tvshow') and dbid.isdigit():
                return dbtype, int(dbid)

    def onClick(self, cid):
        if cid in (L_FIRST, L_GRID):
            if cid == L_GRID and time.time() - getattr(self, '_clicked', 0) < 1:
                return
            self._clicked = time.time()
            title = self.focused_title()
            if title:
                self.open_details(*title)
        elif cid == L_COLLECTIONS:
            chosen = self.collections[self.getControl(L_COLLECTIONS).getSelectedPosition()]
            self.open_page('collections', lambda: self.collection_view(chosen))
        elif cid == L_CATEGORIES:
            chosen = self.categories[self.getControl(L_CATEGORIES).getSelectedPosition()]
            self.open_page('categories', lambda: self.category_view(chosen))
        elif cid == L_LETTERS:
            self.jump(LETTERS[self.getControl(L_LETTERS).getSelectedPosition()])
        elif cid in (B_FILTER, B_TYPE, B_SORT):
            self.open_dropdown({B_FILTER: 'filter', B_TYPE: 'type', B_SORT: 'sort'}[cid], cid)
        elif cid == L_DROPDOWN:
            self.dd_select(self.getControl(L_DROPDOWN).getSelectedPosition())
        elif cid in (B_PLAY, B_SHUFFLE):
            self.play_all(shuffle=cid == B_SHUFFLE)
        elif cid in TAB_IDS:
            # like Plex: moving along the tabs only moves the focus, OK opens the page
            if TAB_IDS[cid] == 'recommended':
                return self.close_to('recommended')
            if TAB_IDS[cid] != self.tab:
                self.swap(lambda: self.show_tab(TAB_IDS[cid]))

    def swap(self, change, head=False, ahead=None):
        """Page changes without jumps: fade the content out, change it, wait until the first titles are there or Kodi has
        filled the new listing (and moved to its first title), fade it back in. ahead: runs during the fade."""
        began = time.monotonic()
        self.setProperty('fade', '1')
        if head:
            self.setProperty('fadehead', '1')
        try:
            if ahead:
                ahead()
            xbmc.sleep(max(1, 110 - int((time.monotonic() - began) * 1000)))
            change()
            end = time.time() + 2.5
            while time.time() < end and self.getProperty('first') != '1' and (self.getProperty('loading') == '1' or self._reset_pos):
                xbmc.sleep(20)
            xbmc.sleep(60)
        finally:
            self.setProperty('fade', '')
            self.setProperty('fadehead', '')

    def to_sidebar(self):
        if self.collection:         # opened from a film page: the side menu belongs to the hub below that
            return
        self.close_to('sidebar')

    # ---------------- details
    def open_details(self, dbtype, dbid, start=None):
        from resources.lib import details
        under = {name: self.getProperty(name) for name in HUB_PROPERTIES}
        under['fades'] = '' if self.collection else '1'     # see build_still.py

        def hide_for_playback():
            # the detail page starts a video: this dialog must not stay on top of it
            self.reopen = True
            self.setProperty('instant', '1')
            self.close()
            if self.on_playback:
                self.on_playback()
        details.open_details(dbtype, dbid, under=under, on_playback=hide_for_playback, start=start)

    # ---------------- alphabet
    def jump(self, letter):
        target = LETTERS.index(letter)
        page = self.getProperty('page')
        if page == 'collections':
            idx = next((i for i, c in enumerate(self.collections) if letter_rank(c['sort']) >= target), None)
            if idx is not None:
                xbmc.executebuiltin(f'SetFocus({L_COLLECTIONS},{idx},absolute)')
            return
        n = int(info(f'Container({L_GRID}).NumItems') or 0)
        if not n:
            return
        desc = self.getProperty('sortorder') == 'descending'
        rank = lambda i: letter_rank(info(f'Container({L_GRID}).ListItemAbsolute({i}).SortLetter'))
        # Kodi's own sort letters are ordered: binary search for the first item of that letter
        lo, hi = 0, n - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if (rank(mid) >= target) if not desc else (rank(mid) <= target):
                hi = mid
            else:
                lo = mid + 1
        xbmc.executebuiltin(f'SetFocus({L_GRID},{lo},absolute)')

    # ---------------- dropdowns (filter / type / sort)
    def open_dropdown(self, kind, button, items=None):
        if items is None:
            items = self.dd_items(kind)
        if not items:
            return
        self.dd = {'kind': kind, 'items': items, 'button': button, 'parent': self.dd if kind == 'values' else None}
        lst = self.getControl(L_DROPDOWN)
        lst.reset()
        for it in items:
            li = xbmcgui.ListItem(it['label'], it.get('label2', ''), offscreen=True)
            if it.get('active'):
                li.setProperty('active', '1')
            lst.addItem(li)
        rows = min(len(items), DD_ROWS)
        self.getControl(I_DROPDOWN).setHeight(rows * DD_ROW + 20)
        lst.setHeight(rows * DD_ROW)
        self.getControl(G_DROPDOWN).setPosition(self.button_x(button), 190)
        self.setProperty('dd', kind)
        active = next((i for i, it in enumerate(items) if it.get('active')), 0)
        lst.selectItem(active)
        self.setFocusId(L_DROPDOWN)

    def button_x(self, button):
        """Left edge of a filter-bar button (grouplists don't report child positions): estimated from
        the label widths so the dropdown opens under its button."""
        def width(prop):
            text = self.getProperty(prop)
            return 44 + 17 * len(text) + 54 if text else 0
        x = 70
        if button in (B_TYPE, B_SORT):
            x += width('f_filter') + (14 if self.getProperty('f_filter') else 0)
        if button == B_SORT:
            x += width('f_type') + 14 + 17 * len(self.getProperty('l_by')) + 14
        return min(x, 1920 - 540)

    def dd_items(self, kind):
        view, meta = self.view, self.meta[self.view['type']]
        if kind == 'filter':
            f = view.get('filter')
            items = [{'label': S.get(S.ALL), 'active': not f, 'do': ('filter', None)}]
            bools = [x for x in meta['filters'] if x['filterType'] == 'boolean']
            # Plex's order, but the everyday ones first
            bools.sort(key=lambda x: x['filter'] not in ('unwatched', 'unwatchedLeaves', 'inProgress'))
            for x in bools:
                items.append({'label': x['title'], 'active': bool(f) and f['filter'] == x['filter'],
                              'do': ('filter', {'filter': x['filter'], 'value': 1, 'label': x['title']})})
            for x in meta['filters']:
                if x['filterType'] != 'boolean':
                    active = bool(f) and f['filter'] == x['filter']
                    items.append({'label': x['title'], 'label2': (f['label'] + '  ›') if active else '›',
                                  'active': active, 'do': ('values', x)})
            return items
        if kind == 'type':
            return [{'label': m['title'], 'active': m['type'] == view['type'], 'do': ('type', m['type'])}
                    for m in self.meta.values()]
        key, desc = view['sort']
        return [{'label': s['title'], 'label2': ('↓' if desc else '↑') if s['key'] == key else '',
                 'active': s['key'] == key, 'do': ('sort', s['key'])} for s in meta['sorts']]

    def dd_select(self, pos):
        if not self.dd or not 0 <= pos < len(self.dd['items']):
            return
        what = self.dd['items'][pos]['do']
        view = dict(self.view)
        if what[0] == 'values':
            return self.open_values(what[1])
        if what[0] == 'back':
            return self.dd_back()
        if what[0] == 'filter':
            view['filter'] = what[1]
        elif what[0] == 'type':
            view['type'], view['filter'] = what[1], None
            view['sort'] = ('titleSort', False)
        elif what[0] == 'sort':
            key, desc = view['sort']
            if what[1] == key and key != 'random':
                view['sort'] = (key, not desc)       # like Plex: choosing the active sort flips it
            else:   # titles A-Z, everything else newest/highest first
                view['sort'] = (what[1], what[1] not in ('titleSort', 'random'))
        button = self.dd['button']
        self.close_dropdown(refocus=False)
        self.swap(lambda: self.show_view(view))
        self.setFocusId(button if self.getProperty({B_FILTER: 'f_filter', B_TYPE: 'f_type', B_SORT: 'f_sort'}[button]) else L_GRID)

    def open_values(self, flt):
        try:
            path, _, query = flt['key'].partition('?')   # some keys already carry ?type=
            params = dict(urllib.parse.parse_qsl(query))
            params.setdefault('type', self.meta[self.view['type']]['plex_type'])
            mc = plex.request(path, timeout=15, **params)['MediaContainer']
        except Exception as exc:
            log(f'filter values {flt["key"]}: {exc!r}', xbmc.LOGWARNING)
            return
        cur = self.view.get('filter')
        items = [{'label': '‹  ' + flt['title'], 'do': ('back',)}]
        values = mc.get('Directory', [])
        for d in texts.genres(values) if flt['filter'] == 'genre' else values:
            active = bool(cur) and cur['filter'] == flt['filter'] and str(cur['value']) == str(d['key'])
            items.append({'label': d['title'], 'active': active,
                          'do': ('filter', {'filter': flt['filter'], 'value': d['key'], 'label': d['title']})})
        self.open_dropdown('values', self.dd['button'], items)

    def dd_back(self):
        parent = self.dd.get('parent') if self.dd else None
        if parent:
            button = parent['button']
            self.dd = None
            return self.open_dropdown(parent['kind'], button, parent['items'])
        self.close_dropdown()

    def close_dropdown(self, refocus=True):
        button = self.dd['button'] if self.dd else None
        self.dd = None
        self.setProperty('dd', '')
        if refocus and button:
            self.setFocusId(button)

    # ---------------- play / shuffle
    def play_all(self, shuffle):
        view, meta = self.view, self.meta[self.view['type']]
        sort = {'method': 'random'} if shuffle else {'method': self.getProperty('sortby'),
                                                      'order': self.getProperty('sortorder')}
        res = jsonrpc('Files.GetDirectory', directory=self.getProperty('path'), media='video',
                      properties=['title'], sort=sort, limits={'start': 0, 'end': 60})
        files = res.get('files') or []
        items = []
        if meta['kodi'] == 'movies':
            items = [{'movieid': f['id']} for f in files if f.get('type') == 'movie' and f.get('id')]
        else:
            from resources.lib import ops
            for f in files[:12 if shuffle else 3]:
                eps = [e for e in ops.episodes(f['id']) if e['season'] > 0]
                if shuffle:
                    random.shuffle(eps)
                items += [{'episodeid': e['episodeid']} for e in eps[:25]]
            if shuffle:
                random.shuffle(items)
        if not items:
            return
        jsonrpc('Playlist.Clear', playlistid=1)
        jsonrpc('Playlist.Add', playlistid=1, item=items[:100])
        self.close_to('recommended')
        if self.on_playback:            # the film page below makes room, too, and waits for the video
            self.on_playback(starting=True)
        jsonrpc('Player.Open', item={'playlistid': 1, 'position': 0})


def build_categories(section, type_meta):
    """Genre tiles: exact title counts from Plex, artwork of each genre's best-rated title (a different
    one per tile where possible), tinted in that artwork's own colour."""
    from concurrent.futures import ThreadPoolExecutor
    order = plex.request(f'/library/sections/{section}/genre', type=type_meta['plex_type'])['MediaContainer']
    genres = [(str(d['key']), d['title']) for d in order.get('Directory', [])]

    def top(genre):
        mc = plex.request(f'/library/sections/{section}/all', timeout=20, type=type_meta['plex_type'],
                          genre=genre[0], sort='audienceRating:desc',
                          excludeElements='Genre,Country,Director,Writer,Role,Producer,Collection,Label,Guid,Image,Media,Field',
                          excludeFields='summary,tagline',
                          **{'X-Plex-Container-Start': 0, 'X-Plex-Container-Size': 12})['MediaContainer']
        return int(mc.get('totalSize') or mc.get('size') or 0), [m for m in mc.get('Metadata', []) if m.get('art')]

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(top, genres))
    used, cats = set(), []
    for (key, title), (count, cands) in zip(genres, results):
        if not count:
            continue
        pick = next((m for m in cands if m['ratingKey'] not in used), cands[0] if cands else None)
        if pick:
            used.add(pick['ratingKey'])
        colors = (pick or {}).get('UltraBlurColors') or {}
        cats.append({'key': key, 'title': title, 'count': count,
                     'art': plex.image_url(pick.get('art'), 960, 540) if pick else '',
                     'tint': vivid(colors.get('topLeft') or colors.get('bottomLeft'))})
    return cats


# ---------------------------------------------------------------- entry points (service)
def open_library(tab):
    global ACTIVE
    if ACTIVE:
        return
    opened, hub = time.monotonic(), xbmcgui.getCurrentWindowId()
    hub_n = hub - 10000 if hub > 11000 else hub
    section = HOME.getProperty(f'plexux_tabs_{hub_n}')
    if not section:
        return
    log(f'open library {tab} section={section} hub={hub}')
    win = Library(XML, ADDON.getAddonInfo('path'), 'default', '1080i', section=section, hub=hub, tab=tab, opened=opened)
    saved = hub_properties(hub)         # first frame = the hub's background exactly
    for name, value in saved.items():
        if value:
            win.setProperty(name, value)
    win.prepare()
    ACTIVE = win
    try:
        with page_open(), stand_still(win, saved):
            win.doModal()
            while win.reopen and not xbmc.Monitor().abortRequested():
                win.reopen = False
                stop_still(win)
                win.doModal()
    finally:
        ACTIVE = None
    # detail pages opened from here gave the hub their artwork: give it its own back
    hub_window = xbmcgui.Window(hub)
    for name, value in saved.items():
        if value:
            hub_window.setProperty(name, value)
    exit_to = win.exit_to
    del win
    if exit_to == 'sidebar':
        xbmc.executebuiltin('SetFocus(300)')


def open_collection(section, collection, under, on_playback=None, on_close=None):
    """One whole collection (sets.py) on top of a film page or a hub. under: the background shown now."""
    global ACTIVE
    before, hub = ACTIVE, xbmcgui.getCurrentWindowId()
    log(f'open collection {collection["rk"]} section={section}')
    win = Library(XML, ADDON.getAddonInfo('path'), 'default', '1080i', section=str(section), hub=hub, tab='collections',
                  collection=collection, on_playback=on_playback, on_close=on_close)
    for name, value in under.items():
        if value:
            win.setProperty(name, value)
    win.prepare()
    ACTIVE = win
    try:
        with page_open():
            win.doModal()
            while win.reopen and not xbmc.Monitor().abortRequested():
                win.reopen = False
                win.doModal()
    finally:
        ACTIVE = before
        del win


def on_message(method):
    tab = method.split('_', 1)[1]
    if tab == 'sidebar':
        if ACTIVE:
            ACTIVE.to_sidebar()
        return
    if tab in ('library', 'collections', 'categories'):
        open_library(tab)
