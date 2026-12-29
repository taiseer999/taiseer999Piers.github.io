"""Search in the own library: an index of all titles in memory, results while typing (script-plexux-search.xml).

Only what is in Kodi's library (= the synced Plex libraries) can be found, so every result can be played.
"""
import bisect
import os
import platform
import re
import subprocess
import threading
import time
import unicodedata

import xbmc
import xbmcaddon
import xbmcgui

from resources.lib import store
from resources.lib import strings as S
from resources.lib import widgets
from resources.lib.actions import info, log, page_open

ADDON = xbmcaddon.Addon('script.plexux.helper')
XML = 'script-plexux-search.xml'
HOME = xbmcgui.Window(10000)
LIMITS = {'movie': 40, 'tvshow': 40, 'episode': 30, 'person': 20}
PERSON = 'person'
_WORDS = re.compile(r'[^a-z0-9]+')
_MARKS = re.compile('[\u0300-\u036f]+')
_FOLD = str.maketrans({'ß': 'ss', 'æ': 'ae', 'ø': 'o', 'œ': 'oe', 'ð': 'd', 'þ': 'th', 'ł': 'l', '&': ' and '})


def fold(text):
    """Lower case, without accents and punctuation: 'Amélie', "Schindler's" -> 'amelie', 'schindlers'."""
    text = unicodedata.normalize('NFKD', text.lower().replace("'", '').replace('’', '').translate(_FOLD))
    return _WORDS.sub(' ', ''.join(c for c in text if not unicodedata.combining(c))).strip()


def fold_all(names):
    """fold() for a whole list as one text: a few passes in C instead of 120,000 calls (0.8 s instead of 2 s)."""
    text = '\n'.join(names).lower().replace("'", '').replace('’', '').translate(_FOLD)
    text = _MARKS.sub('', unicodedata.normalize('NFKD', text))
    return re.sub(r' *\n *', '\n', re.sub(r'[^a-z0-9\n]+', ' ', text)).strip(' ')


class Titles:
    """All titles of one kind in one text, a line each: str.find over it is C speed (box, 120,000 names: 2-25 ms per
    typed letter; comparing them one by one took 930 ms). native/search/src/titles.rs does the same in Rust."""

    def __init__(self, rows):
        self.ids = [r[0] for r in rows]
        lines = fold_all([(r[1] or '').replace('\n', ' ') for r in rows]).split('\n') if rows else []
        self.text, self.starts = self._text(lines)
        self.tight = None                  # the same without spaces, only built when needed

    @staticmethod
    def _text(lines):
        starts, at = [], 1
        for line in lines:
            starts.append(at)
            at += len(line) + 2            # every line: a space in front (= start of a word) and the line break
        return '\n ' + '\n '.join(lines) + '\n', starts

    @staticmethod
    def _hits(text, starts, needle, cap):
        out, at = [], text.find(needle)
        while at >= 0 and len(out) < cap:
            out.append(bisect.bisect_right(starts, at + (needle[0] == '\n')) - 1)
            at = text.find(needle, text.index('\n', at + 1))
        return out

    def _line(self, n):
        return self.text[self.starts[n]:self.text.index('\n', self.starts[n])]

    def find(self, words, limit):
        """Ids, best first: the title itself, titles starting with the term, with a word starting with it, with all
        words, and from three letters on titles that contain it anywhere."""
        joined, longest = ' '.join(words), max(words, key=len)
        found = {}

        def add(lines, by_length=False):
            fresh = {n: self._line(n) for n in lines if self.ids[n] not in found}
            for n in sorted(fresh, key=lambda n: (len(fresh[n]) if by_length else 0, fresh[n])):
                found.setdefault(self.ids[n])
            return len(found) >= limit

        def hits(needle, cap=600):
            return self._hits(self.text, self.starts, needle, cap)
        if (add(hits(f'\n {joined}\n')) or add(hits(f'\n {joined}', 3000), True) or add(hits(f' {joined}'))
                or len(words) > 1 and add(n for n in hits(f' {longest}', 3000)
                                          if all(f' {w}' in self._line(n) for w in words)) or len(joined) < 3):
            return list(found)[:limit]
        if add(n for n in hits(longest, 3000) if all(w in self._line(n) for w in words)):
            return list(found)[:limit]
        if found:
            return list(found)
        if self.tight is None:             # "spiderman" -> Spider-Man
            self.tight = self._text(self.text[1:-1].replace(' ', '').split('\n'))
        joined = joined.replace(' ', '')

        def from_a_word(n):                # not "tom ha" in "Phantom Hawk"
            parts = self._line(n).split()
            return any(''.join(parts[i:]).startswith(joined) for i in range(len(parts)))
        add(n for n in self._hits(*self.tight, joined, 600) if from_a_word(n))
        return list(found)[:limit]


class Native:
    """The same index in Rust (native/search), a small process beside Kodi: 17 times faster to build, a fifth of the
    time per letter, and its work never holds up Python or the user interface."""

    def __init__(self):
        path = os.path.join(ADDON.getAddonInfo('path'), 'resources', 'bin', platform.machine(), 'plexux-search')
        if not os.access(path, os.X_OK):
            os.chmod(path, 0o755)          # Kodi installs from a zip without the executable bit; missing: OSError
        self.process = subprocess.Popen([path], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.kinds = []

    def _answer(self):
        line = self.process.stdout.readline()
        if not line:
            raise OSError('search process ended')
        return line.decode().rstrip('\n')

    def load(self, kind, text):
        data = text.encode()
        self.process.stdin.write(f'L {kind} {len(data)}\n'.encode() + data)
        self.process.stdin.flush()
        if kind not in self.kinds:
            self.kinds.append(kind)
        return int(self._answer())

    def find(self, term, limits):
        wanted = ','.join(str(limits[kind]) for kind in self.kinds)
        self.process.stdin.write(f'F {wanted}\t{term}\n'.encode())
        self.process.stdin.flush()
        return {kind: [int(i) for i in ids.split(',') if i]
                for kind, ids in zip(self.kinds, self._answer().split(';'))}

    def close(self):
        self.process.stdin.close()         # it ends at the end of its input
        self.process.stdout.close()
        self.process.wait(2)


class Fallback:
    """Without a program for this device's processor: the Python version."""

    def __init__(self):
        self.kinds = {}

    def load(self, kind, text):
        rows = [line.split('\t', 1) for line in text.split('\n') if '\t' in line]
        self.kinds[kind] = Titles([(int(i), name) for i, name in rows])
        return len(rows)

    def find(self, term, limits):
        words = fold(term).split()
        return {kind: titles.find(words, limits[kind]) if words and titles.ids and limits[kind] else []
                for kind, titles in self.kinds.items()}

    def close(self):
        self.kinds = {}


def _title_list(table, column, names, where=''):
    """One text 'id<tab>title' per line, put together inside SQLite: no Python object per row."""
    return ' UNION ALL '.join(
        f"SELECT group_concat({column} || char(9) || replace(replace({name}, char(10), ' '), char(9), ' '), char(10)) "
        f"FROM {table} WHERE {name} <> '' {where}" for name in names)


class Index:
    """Titles per kind; read again after library changes."""
    QUERIES = {
        'movie': _title_list('movie', 'idMovie', ('c00', 'c16')),
        'tvshow': _title_list('tvshow', 'idShow', ('c00', 'c09')),
        'episode': _title_list('episode', 'idEpisode', ('c00',)),
        PERSON: _title_list('actor', 'actor_id', ('name',), "AND actor_id IN (SELECT actor_id FROM actor_link "
                                                            "WHERE media_type IN ('movie', 'tvshow'))"),
    }

    # reading 95000 names takes 300 ms, after every stop and every tick; asking whether any came or went takes 0.3 ms
    CHANGED = {PERSON: 'SELECT max(rowid), count(*) FROM actor_link'}

    def __init__(self):
        self._lock = threading.Lock()              # the engine
        self._reading = threading.Lock()           # the database: letters are answered from the old titles meanwhile
        self._engine = None
        self._loaded = {}                          # kind -> hash of its titles
        self._state = {}                           # kind -> answer of CHANGED when it was read
        self.stale = True

    def prepare(self):
        with self._reading:
            if not self.stale:
                return
            self.stale = False
            started, counts = time.monotonic(), {}
            with store.connect() as db:
                for kind, sql in self.QUERIES.items():
                    state = db.execute(self.CHANGED[kind]).fetchone() if kind in self.CHANGED else None
                    if state and kind in self._loaded and self._state.get(kind) == tuple(state):
                        continue
                    text = '\n'.join(r[0] for r in db.execute(sql) if r[0])
                    with self._lock:
                        if self._engine is None:
                            self._start()
                        if self._loaded.get(kind) != hash(text):
                            counts[kind] = self._engine.load(kind, text)
                            self._loaded[kind] = hash(text)
                    self._state[kind] = state and tuple(state)
            log(f'search index ({type(self._engine).__name__}): {counts} in {(time.monotonic() - started) * 1000:.0f} ms')

    def _start(self):
        self._loaded = {}
        try:
            self._engine = Native()
        except OSError as exc:
            log(f'search: Python instead of the native index ({exc!r})')
            self._engine = Fallback()

    def find(self, term):
        """{kind: [ids]}, best matches first."""
        letters = len(fold(term).replace(' ', ''))
        if not letters:
            return dict.fromkeys(LIMITS, ())
        # one or two letters match thousands of episode titles and names
        limits = {kind: 0 if kind in ('episode', PERSON) and letters < 3 else n for kind, n in LIMITS.items()}
        term = term.replace('\n', ' ').replace('\t', ' ')
        if len(self._loaded) < len(self.QUERIES):            # the very first time; later it is renewed on the side
            self.prepare()
        try:
            with self._lock:
                return self._engine.find(term, limits)
        except (OSError, ValueError) as exc:                 # the process is gone: go on in Python
            log(f'search: native index lost ({exc!r})', xbmc.LOGWARNING)
            with self._lock:
                self._engine, self._loaded, self.stale = Fallback(), {}, True
            self.prepare()
            with self._lock:
                return self._engine.find(term, limits)

    def close(self):
        with self._lock:
            engine, self._engine, self._loaded = self._engine, None, {}
        if engine:
            engine.close()


INDEX = Index()


def _load(db, kind, ids):
    if not ids:
        return []
    if kind == PERSON:
        marks = ','.join('?' * len(ids))
        counts = {r[0]: r[1] for r in db.execute(
            f"SELECT actor_id, COUNT(DISTINCT media_type || media_id) FROM actor_link WHERE actor_id IN ({marks}) "
            "AND media_type IN ('movie', 'tvshow') GROUP BY actor_id", tuple(ids))}
        art = {r[0]: r[1] for r in db.execute(
            f"SELECT media_id, url FROM art WHERE media_type = 'actor' AND type = 'thumb' AND media_id IN ({marks})",
            tuple(ids))}
        rows = {r[0]: r[1] for r in db.execute(f'SELECT actor_id, name FROM actor WHERE actor_id IN ({marks})', tuple(ids))}
        return [{'type': PERSON, 'id': i, 'title': rows[i], 'count': counts.get(i, 0), 'thumb': art.get(i, '')}
                for i in ids if i in rows]
    items = store.by_ids(db, kind, ids)
    return store.add_art(db, [items[i] for i in ids if i in items])


def find(db, term):
    """{kind: [items]} for a typed term."""
    return {kind: _load(db, kind, found) for kind, found in INDEX.find(term).items()}


def of_person(db, actor_id):
    """Movies and shows of the library with this person (cast and crew), newest first."""
    out = dict.fromkeys(LIMITS, ())
    for kind, loader, column, date in (('movie', store.movies, 'idMovie', 'premiered'), ('tvshow', store.shows, 'idShow', 'c05')):
        where = (f"WHERE v.{column} IN (SELECT media_id FROM actor_link WHERE actor_id = ? AND media_type = ? UNION "
                 f"SELECT media_id FROM director_link WHERE actor_id = ? AND media_type = ?)")
        out[kind] = store.add_art(db, loader(db, where, (actor_id, kind, actor_id, kind), f'ORDER BY v.{date} DESC', 60))
    return out


def newest(db):
    """Shown before anything is typed."""
    out = dict.fromkeys(LIMITS, ())
    out['movie'] = store.add_art(db, store.movies(db, '', (), 'ORDER BY v.dateAdded DESC, v.idMovie DESC', 20))
    out['tvshow'] = store.add_art(db, store.shows(db, '', (), 'ORDER BY v.dateAdded DESC, v.idShow DESC', 20))
    return out


# ---------------------------------------------------------------- the page
LISTS = {'movie': 501, 'tvshow': 502, 'episode': 503, PERSON: 504}
KEYS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'
KEY_ID, SPACE, DELETE, CLEAR, KEYBOARD = 1000, 1101, 1102, 1103, 1104
GHOST, GHOST_AFTER = 200, 0.2         # copy of the lists, see build_search.py; it has faded out before it is filled
KEY_A, KEY_0 = 0xF041, 0xF030          # button codes of a real keyboard
ACTIVE = None


class Search(xbmcgui.WindowXMLDialog):
    def __init__(self, *args, **kwargs):
        self.term = ''
        self.person = None             # (id, name) while a person's titles are shown
        self.reopen = False
        self.items = {kind: [] for kind in LISTS}
        self._ready = False
        self._stop = threading.Event()
        self._changed = threading.Event()
        self._fill_lock = threading.Lock()
        self._bg = {'url': None, 'at': 0, 'pending': None}
        self._last_key = KEY_ID
        self._shown = {}               # window property -> value: each call to Kodi waits for a drawn frame
        self._ghosts, self._ghost_ids = {}, {kind: [] for kind in LISTS}
        self._ghost_at = None          # when the copy may be shown again

    def prop(self, name, value):
        if self._shown.get(name, '') != value:
            self._shown[name] = value
            self.setProperty(name, value)

    def onInit(self):
        self._stop.clear()
        if not self._ready:
            self._ready = True
            self.lists = {kind: self.getControl(cid) for kind, cid in LISTS.items()}
            self._ghosts = {kind: self.getControl(cid + GHOST) for kind, cid in LISTS.items()}
            for prop, sid in (('l_hint', S.SEARCH_HINT), ('l_space', S.SPACE), ('l_delete', S.DELETE),
                              ('l_clear', S.CLEAR), ('l_keyboard', S.KEYBOARD), ('h_episode', S.EPISODES),
                              ('h_person', S.PEOPLE)):
                self.prop(prop, S.get(sid))
            self.setFocusId(KEY_ID)
            self._changed.set()
            from resources.lib import library
            library.appear(self)
        threading.Thread(target=self._work, daemon=True).start()

    def close(self):
        self._stop.set()
        self._changed.set()
        from resources.lib import library
        library.bring_back()
        super().close()

    # ---------------- results (one worker: only the newest term counts)
    def _work(self):
        with store.connect() as db:              # opening it for every letter would take longer than the search
            self._answer(db)

    def _answer(self, db):
        monitor = xbmc.Monitor()
        while not self._stop.is_set() and not monitor.abortRequested():
            if self._changed.wait(0.1):
                self._changed.clear()
                if self._stop.is_set():
                    break
                try:
                    self._update(db)
                except Exception as exc:
                    log(f'search {self.term!r}: {exc!r}', xbmc.LOGERROR)
                    self.prop('ghost', '')
            try:
                self._refill_ghosts()
                self._follow_background()
            except Exception as exc:
                log(f'search background: {exc!r}', xbmc.LOGWARNING)
        if monitor.abortRequested():
            self.close()

    def _update(self, db):
        started, term, person = time.monotonic(), self.term, self.person
        result = of_person(db, person[0]) if person else find(db, term) if fold(term) else newest(db)
        if term != self.term or person != self.person:
            return self._changed.set()       # typed on meanwhile
        found = time.monotonic()
        rows = {}
        for kind in LISTS:
            if [i['id'] for i in result[kind]] != [i['id'] for i in self.items[kind]]:
                rows[kind] = [self.list_item(i) for i in result[kind]]
                self.items[kind] = list(result[kind])
        for kind, items in rows.items():
            self.lists[kind].reset()
            self.lists[kind].addItems(items)
        typed = bool(person or fold(term))
        self.prop('h_movie', S.get(S.MOVIES) if typed else f'{S.get(S.SEARCH_RECENT)}: {S.get(S.MOVIES)}')
        self.prop('h_tvshow', S.get(S.SHOWS) if typed else f'{S.get(S.SEARCH_RECENT)}: {S.get(S.SHOWS)}')
        self.prop('empty', '' if any(result.values()) else S.get(S.SEARCH_NOTHING))
        self.prop('ghost', '')
        self._ghost_at = time.monotonic() + GHOST_AFTER
        now = time.monotonic()
        log(f'search: {sum(len(r) for r in result.values())} results, found in {(found - started) * 1000:.0f} ms, '
            f'shown after {(now - started) * 1000:.0f} ms')

    def _refill_ghosts(self):
        """The results on screen once more, for the change at the next letter."""
        if self._ghost_at is None or time.monotonic() < self._ghost_at or self._changed.is_set():
            return
        self._ghost_at = None
        for kind, control in self._ghosts.items():
            visible = self.items[kind][:7]
            ids = [i['id'] for i in visible]
            if ids != self._ghost_ids[kind]:
                items = [self.list_item(i) for i in visible]
                control.reset()
                control.addItems(items)
                self._ghost_ids[kind] = ids
        if not self._changed.is_set() and self.getFocusId() >= KEY_ID:
            self.prop('ghost', '1')

    @staticmethod
    def list_item(item):
        if item['type'] == PERSON:
            li = xbmcgui.ListItem(item['title'], offscreen=True)
            li.setArt({'thumb': item['thumb'] or 'DefaultActor.png'})
            li.setProperty('sub', S.get(S.TITLE if item['count'] == 1 else S.TITLES, item['count']))
            return li
        li = widgets.list_item(item)[1]
        if item['type'] == 'episode':
            li.setLabel(item['title'])
            li.setProperty('sub', f"{item['show']}  ·  S{item['season']} E{item['episode']}")
        else:
            li.setProperty('sub', item['premiered'][:4])
        return li

    def _follow_background(self):
        from resources.lib import library
        focus = self.getFocusId()
        if focus in LISTS.values() and focus != LISTS[PERSON]:
            library.Library._update_background(self, focus)

    # ---------------- typing
    def set_term(self, term):
        self.person = None
        self.term = term.lstrip()[:40]
        self.prop('term', self.term)
        self._changed.set()

    def show_keys(self):
        """Back to the letters with the results at their start again."""
        shown = [self.lists[kind] for kind in LISTS if self.items[kind]]
        for control in shown:
            if control.getSelectedPosition() > 0:
                control.selectItem(0)
        if shown:
            self.setFocus(shown[0])                 # scrolls up to the first row
        self.setFocusId(self._last_key)
        self._ghost_at = time.monotonic() + 0.5     # when they have stopped moving

    def show_results(self):
        first = next((cid for kind, cid in LISTS.items() if self.items[kind]), None)
        if first:
            self._ghost_at = None
            self.prop('ghost', '')                  # the copy has no focus
            self.setFocusId(first)

    def onFocus(self, cid):
        if cid >= KEY_ID:
            self._last_key = cid

    def onAction(self, action):
        aid = action.getId()
        if aid in (xbmcgui.ACTION_NAV_BACK, xbmcgui.ACTION_PREVIOUS_MENU):
            if self.person:                     # back to the results the person came from
                self.person = None
                self.prop('term', self.term)
                self._changed.set()
                return self.show_keys()
            if self.getFocusId() in LISTS.values():
                return self.show_keys()
            return self.close()
        code = action.getButtonCode() & 0xFFFF
        if KEY_A <= code < KEY_A + 26:
            self.set_term(self.term + KEYS[code - KEY_A])
        elif KEY_0 <= code < KEY_0 + 10:
            self.set_term(self.term + chr(ord('0') + code - KEY_0))
        elif aid == xbmcgui.ACTION_CONTEXT_MENU and self.getFocusId() in LISTS.values():
            item = self.focused()
            if item and item['type'] != PERSON:
                from resources.lib import menu
                menu.item_menu(item['type'], item['id'], open_page=self.open_details)

    def focused(self):
        kind = next((k for k, cid in LISTS.items() if cid == self.getFocusId()), None)
        position = self.lists[kind].getSelectedPosition() if kind else -1
        return self.items[kind][position] if 0 <= position < len(self.items.get(kind) or ()) else None

    def onClick(self, cid):
        if KEY_ID <= cid < KEY_ID + len(KEYS):
            self.set_term(self.term + KEYS[cid - KEY_ID])
        elif cid == SPACE:
            self.set_term(self.term + ' ')
        elif cid == DELETE:
            self.set_term(self.term[:-1])
        elif cid == CLEAR:
            self.set_term('')
        elif cid == KEYBOARD:                   # Kodi's own keyboard: phone apps type into it
            text = xbmcgui.Dialog().input(S.get(S.SEARCH_HINT), defaultt=self.term)
            if text:
                self.set_term(text)
        elif cid in LISTS.values():
            item = self.focused()
            if not item:
                return
            if item['type'] == PERSON:
                self.person = (item['id'], item['title'])
                self.prop('term', item['title'])
                self._changed.set()
                return self.show_keys()
            self.open_details(item['type'], item['id'])

    def open_details(self, dbtype, dbid, start=None):
        from resources.lib import details
        under = {name: self.getProperty(name) for name in details.HUB_PROPERTIES}
        under['fades'] = '1'            # see build_still.py

        def hide_for_playback():
            self.reopen = True
            self.close()
        details.open_details(dbtype, dbid, under=under, on_playback=hide_for_playback, start=start)


def open_search():
    global ACTIVE
    if ACTIVE:
        return
    from resources.lib import library
    from resources.lib.details import hub_properties
    below = hub_properties(xbmcgui.getCurrentWindowId())
    window = Search(XML, ADDON.getAddonInfo('path'), 'default', '1080i')
    for name, value in below.items():           # first frame = the hub's background exactly
        if value:
            window.setProperty(name, value)
    ACTIVE = window
    try:
        with page_open(), library.stand_still(window, below):
            window.doModal()
            while window.reopen and not xbmc.Monitor().abortRequested():
                window.reopen = False
                library.stop_still(window)
                window.doModal()
    finally:
        ACTIVE = None
        del window


def on_message(method):
    if method == 'search':
        open_search()
    elif ACTIVE and method == 'search_results':
        ACTIVE.show_results()
    elif ACTIVE and method == 'search_keys':
        ACTIVE.show_keys()
