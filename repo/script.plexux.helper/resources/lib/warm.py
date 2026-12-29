"""Fetched while nobody is waiting: what a page would otherwise have to ask the Plex server for while it opens.

Colours: Plex paints every title's page in colours of its artwork. All of a library's come in one answer and are kept in
a small text file, so a page has them in its first frame. Pictures: those of the episodes, for the seasons the rows of the
home screens lead to, and of the actors; Kodi keeps them in its own picture cache from then on.
"""
import os
import shutil
import sqlite3
import urllib.parse

import xbmcvfs

from resources.lib import plex
from resources.lib import store
from resources.lib.actions import log

FOLDER = 'special://profile/addon_data/script.plexux.helper/colours/'
CORNERS = ('topLeft', 'topRight', 'bottomLeft')
PAGE = 500                   # titles per answer: all films at once are 3 MB of text to take apart
LEAVE_OUT = {'excludeElements': 'Media,Genre,Country,Guid,Rating,Collection,Director,Writer,Role,Image,Field,Label,Producer',
             'excludeFields': 'summary,tagline,file'}
MOST = 800                   # pictures per round
FACES = 8                    # of a cast row are seen without moving in it
ROOM = 5 << 30               # bytes free on the box before the actors of the whole library are stored (47 KB each)
CAST = ("FROM actor_link l JOIN art a ON a.media_id = l.actor_id AND a.media_type = 'actor' AND a.type = 'thumb' "
        'WHERE l.cast_order < ?')


def _folder():
    return xbmcvfs.translatePath(FOLDER)


# ---------------------------------------------------------------- colours
def colours(rating_key):
    """{'topLeft': 'rrggbb', ...} of a film or show, or None. From disk each time: 0.2 ms, nothing stays in memory."""
    if not rating_key:
        return None
    wanted = f'\n{rating_key} '.encode()
    try:
        names = os.listdir(_folder())
    except OSError:
        return None
    for name in names:
        try:
            with open(os.path.join(_folder(), name), 'rb') as f:
                text = f.read()
        except OSError:
            continue
        at = text.find(wanted)
        if at >= 0:
            values = text[at + len(wanted):text.find(b'\n', at + 1)].decode().split()
            return dict(zip(CORNERS, values)) if len(values) == len(CORNERS) else None
    return None


def learn_colours():
    """The colours of every library Kodi knows, again only when Plex says that something changed in it."""
    with store.connect() as db:
        known = {str(s[0]) for s in store.sections(db)}
    os.makedirs(_folder(), exist_ok=True)
    for section in plex.request('/library/sections')['MediaContainer'].get('Directory') or []:
        key, kind = str(section['key']), {'movie': 1, 'show': 2}.get(section.get('type'))
        if key not in known or not kind:
            continue
        path = os.path.join(_folder(), key + '.txt')
        stamp = str(section.get('contentChangedAt') or section.get('updatedAt') or '')
        try:
            with open(path) as f:
                if f.readline().strip() == stamp:
                    continue
        except OSError:
            pass
        lines, start = [], 0
        while True:
            answer = plex.request(f'/library/sections/{key}/all', type=kind, **LEAVE_OUT, **{
                'X-Plex-Container-Start': start, 'X-Plex-Container-Size': PAGE})['MediaContainer']
            titles = answer.get('Metadata') or []
            for title in titles:
                found = title.get('UltraBlurColors') or {}
                if all(found.get(c) for c in CORNERS):
                    lines.append(' '.join([title['ratingKey'], *(found[c] for c in CORNERS)]))
            start += len(titles)
            if len(titles) < PAGE:
                break
        with open(path + '.tmp', 'w') as f:
            f.write('\n'.join([stamp, *lines, '']))
        os.replace(path + '.tmp', path)
        log(f'colours of {len(lines)} titles in library {key}')


# ---------------------------------------------------------------- pictures
def _seasons(db, entries):
    """Kodi's ids of the seasons these titles open with, in the order of the rows."""
    found = []
    for entry in entries:
        info = dict(entry[5])
        kind, dbid = info.get('setMediaType'), info.get('setDbId')
        if kind == store.SHOW:
            episode = store.next_episode(db, dbid)
            dbid = episode and episode['episodeid']
        if kind in (store.SHOW, store.EPISODE) and dbid:
            row = db.execute('SELECT idSeason FROM episode WHERE idEpisode = ?', (dbid,)).fetchone()
            if row and row[0] not in found:
                found.append(row[0])
    return found


def _faces(db, entries):
    """The actors a page shows without moving along them, of the titles in the rows."""
    urls = []
    for entry in entries:
        info = dict(entry[5])
        kind, dbid = info.get('setMediaType'), info.get('setDbId')
        if kind == store.EPISODE:                   # its page shows the cast of the whole show
            row = db.execute('SELECT idShow FROM episode WHERE idEpisode = ?', (dbid,)).fetchone()
            kind, dbid = store.SHOW, row and row[0]
        urls += [r[0] for r in db.execute(f"SELECT a.url {CAST} AND l.media_type = ? AND l.media_id = ? ORDER BY l.cast_order",
                                          (FACES, kind, dbid))]
    return urls


def _all_faces(textures):
    """The same for the rest of the library, only those Kodi has not stored. 11 ms for the first, 240 ms when none is left."""
    db = sqlite3.connect(f'file:{store._database("MyVideos")}?mode=ro', uri=True, timeout=5)
    try:
        db.execute('ATTACH ? AS t', (f'file:{textures}?mode=ro',))
        return [r[0] for r in db.execute(
            f"SELECT DISTINCT a.url {CAST} AND l.media_type IN ('movie', 'tvshow') AND a.url LIKE 'http%' AND "
            "NOT EXISTS (SELECT 1 FROM t.texture WHERE url = a.url) LIMIT ?", (FACES, MOST))]
    finally:
        db.close()


def missing_pictures(entries, gone=()):
    """URLs of pictures Kodi has not stored yet, what is needed first at the front: the episodes behind these row
    entries, their actors, then the actors of the whole library. PlexKodiConnect only stores posters and artwork: the
    round pictures of a cast row stayed empty until the internet had answered. gone: addresses without a picture."""
    entries = list(entries)
    urls, textures = [], store._database('Textures')
    with store.connect() as db:
        for season in _seasons(db, entries):
            urls += [r[0] for r in db.execute(
                "SELECT a.url FROM episode e JOIN art a ON a.media_id = e.idEpisode AND a.media_type = 'episode' AND "
                "a.type = 'thumb' WHERE e.idSeason = ? ORDER BY CAST(e.c13 AS INTEGER)", (season,))]
        urls += _faces(db, entries)
    cache = sqlite3.connect(f'file:{textures}?mode=ro', uri=True, timeout=5)
    try:
        found = [u for u in dict.fromkeys(urls) if u.startswith('http') and u not in gone
                 and not cache.execute('SELECT 1 FROM texture WHERE url = ?', (u,)).fetchone()][:MOST]
    finally:
        cache.close()
    if len(found) < MOST and shutil.disk_usage(os.path.dirname(textures)).free > ROOM:
        found += [u for u in _all_faces(textures) if u not in gone and u not in found]
    return found[:MOST]


def fetch_picture(url):
    """Kodi stores a picture the moment somebody opens it."""
    with xbmcvfs.File('image://' + urllib.parse.quote(url, safe='') + '/') as f:
        return f.size()
