"""Keeps the home rows current without making them wait: they show what is known, this thread asks the Plex server
and Kodi's database afterwards and reloads the rows only when something really changed."""
import threading
import time

import xbmc
import xbmcgui

from resources.lib import artwork
from resources.lib import search
from resources.lib import warm
from resources.lib import widgets
from resources.lib.actions import log
from resources.lib.setup import CONTINUE, LIBRARY_ROWS

HOME = xbmcgui.Window(10000)
CHECK_EVERY = 10 * 60          # Continue Watching while the box is on (watched on another device)
LISTS_EVERY = 60 * 60          # collections and other Plex lists
IDLE = 6                       # seconds without a key: time for what nobody waits for
MIN_AGE = 20                   # opening several hubs in a row asks the server once


class Refresher(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self._lock = threading.Lock()
        self._due = {'continue': time.monotonic() + 3, 'library': time.monotonic() + 8, 'lists': time.monotonic() + 25}
        self._quick = False        # titles first, their pictures afterwards
        self._force = False        # resume points changed: reload even when Plex's order is the same
        self._last = 0.0
        self._wake = threading.Event()
        self._pictures = None      # still to be stored, None = find out which
        self._gone = set()         # addresses that have none

    def ask(self, what, delay=0.0, force=False):
        """Library changes come in bursts (PlexKodiConnect's sync): each one moves the reload back."""
        with self._lock:
            self._due[what] = time.monotonic() + delay
            self._force = self._force or force
        if not delay:
            self._wake.set()

    def library_changed(self):
        search.INDEX.stale = True
        self.ask('library', 4)

    def fill(self):
        """During the first sync: what has been read since the last time. Its pictures take longer than the next minute."""
        self._quick = True
        self.library_changed()
        self.ask('continue')

    def _take(self):
        now = time.monotonic()
        with self._lock:
            due = [k for k, t in self._due.items() if t <= now]
            for k in due:
                del self._due[k]
            force = self._force
            if 'continue' in due:
                self._force = False
            return due, force

    @staticmethod
    def _bump(prop):
        HOME.setProperty(prop, str(int(time.time() * 10)))

    def _fetch(self, wanted):
        changed = False
        for key, limit in widgets.known_keys():
            if ('continueWatching' in key) == (wanted == 'continue'):
                changed = widgets.fetch_keys(key, limit) or changed
        return changed

    def _write(self, what, quick=False):
        """Rows first, then the signal: the page swaps finished rows and stays still when nothing changed."""
        new = True
        while new:
            started = time.monotonic()
            changed, new = widgets.write_rows(lambda info: (info == 'continue') == (what == 'continue'), quick)
            if changed:
                self._bump(CONTINUE if what == 'continue' else LIBRARY_ROWS)
                log(f'home rows: {what} changed, written in {(time.monotonic() - started) * 1000:.0f} ms')

    def _spare_time(self):
        """Pictures of episodes and actors, a few at a time; the first key pressed ends it."""
        if self._pictures is None:
            self._pictures = warm.missing_pictures(widgets.row_entries(), self._gone)
            if self._pictures:
                log(f'{len(self._pictures)} pictures to store')
        end = time.monotonic() + 2
        while self._pictures and time.monotonic() < end and xbmc.getCondVisibility(f'System.IdleTime({IDLE})'):
            url = self._pictures.pop(0)
            if not warm.fetch_picture(url):
                self._gone.add(url)
        if self._pictures:
            self.ask('spare', 0.3 if xbmc.getCondVisibility(f'System.IdleTime({IDLE})') else IDLE)
        else:
            self._pictures = None

    def run(self):
        monitor = xbmc.Monitor()
        while not monitor.abortRequested():
            self._wake.wait(0.5)
            self._wake.clear()
            due, force = self._take()
            if not due:
                continue
            if xbmc.getCondVisibility('Player.HasVideo'):      # nothing of this is visible now
                for what in due:
                    self.ask(what, 5, force and what == 'continue')
                continue
            for what in due:
                try:
                    if what == 'spare':
                        self._spare_time()
                        continue
                    if what == 'continue' and not force and time.monotonic() - self._last < MIN_AGE:
                        self.ask('continue', MIN_AGE)
                        continue
                    if what == 'continue':
                        self._last = time.monotonic()
                    if what != 'library':
                        if force and what == 'continue':        # watched something here: Kodi knows it before Plex
                            self._write(what)
                        self._fetch(what)
                    if what == 'library' and self._quick:
                        self._quick = False
                        self._write(what, quick=True)
                    self._write(what)
                    self._pictures = None
                    self.ask('spare', 20)
                    if what == 'lists':
                        widgets.tidy_rows()
                        artwork.tidy()
                        warm.learn_colours()
                        from resources.lib import library
                        for section in library.hub_sections().values():
                            library.prepare(section)
                    if what == 'library':
                        if widgets.fetch_season_texts():
                            self._write(what)
                        if search.INDEX.stale:                  # so that the search page answers the first letter at once
                            search.INDEX.prepare()
                        continue
                except Exception as exc:       # server asleep or restarting: the known rows stay
                    log(f'home rows {what}: {exc!r}', xbmc.LOGWARNING)
                with self._lock:
                    self._due.setdefault(what, time.monotonic() + (CHECK_EVERY if what == 'continue' else LISTS_EVERY))
