"""Titles and descriptions in another language than the Plex server has them, only on this device.

PlexUX's PlexKodiConnect does the work (texts.py there): it asks Plex for the texts, keeps them in plex_texts.db and writes
them to Kodi's library. Here are the setting and what Kodi's library does not have: names of genres, texts of seasons.
"""
import contextlib
import sqlite3

import xbmc
import xbmcaddon

from resources.lib import options
from resources.lib import plex
from resources.lib import store
from resources.lib.actions import log

PKC = 'plugin.video.plexkodiconnect'
SERVER, ENGLISH, KODI = 0, 1, 2


def language():
    """The language Kodi's library is in, '' = as on the server."""
    return plex.pkc_setting('textLanguageDone')


def apply():
    """Hands the choice on to PlexKodiConnect, which starts at once."""
    wanted = {ENGLISH: 'en', KODI: xbmc.getLanguage(xbmc.ISO_639_1)}.get(options.number('texts', SERVER), '')
    if not xbmc.getCondVisibility(f'System.HasAddon({PKC})'):      # Kodi logs an error for an unknown add-on
        return
    try:
        addon = xbmcaddon.Addon(PKC)
        if '+plexux' in addon.getAddonInfo('version') and addon.getSetting('textLanguage') != wanted:
            addon.setSetting('textLanguage', wanted)
            log(f'titles and descriptions: {wanted or "as on the server"}')
    except RuntimeError:                # PlexKodiConnect is not installed or just being updated
        pass


def _ask(query, *values):
    try:
        with contextlib.closing(sqlite3.connect(f'file:{store._database("plex_texts")}?mode=ro', uri=True, timeout=5)) as db:
            return db.execute(query, values).fetchall()
    except (OSError, sqlite3.Error) as exc:
        log(f'texts: {exc!r}', xbmc.LOGWARNING)
        return []


def genres(entries):
    """The same list of {'title': ...} with the names Kodi's library uses, in their alphabetical order."""
    now = language()
    if not now:
        return entries
    names = dict(_ask('SELECT pms, name FROM genres WHERE language = ? ORDER BY votes', now))     # the last one wins
    return sorted((dict(e, title=names.get(e['title'], e['title'])) for e in entries), key=lambda e: e['title'].lower())


def summaries(guids):
    """{guid: text} of those that have one in the other language."""
    now, guids = language(), [g for g in guids if g]
    if not now or not guids:
        return {}
    return dict(_ask(f"SELECT guid, summary FROM texts WHERE summary <> '' AND language = ? AND guid IN ({store._marks(guids)})", now, *guids))
