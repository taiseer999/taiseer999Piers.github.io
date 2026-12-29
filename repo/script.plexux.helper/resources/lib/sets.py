"""Plex collections of a title.

Kodi keeps one collection per film and PlexKodiConnect gives it whichever comes first, often a chart list. Plex knows all
of them, so a film page asks Plex: the film series first (the smallest one), then bigger ones like a whole universe.
"""
import threading
import time

from resources.lib import plex
from resources.lib.actions import log

KEEP = 600               # s a library's list of collections is used before it is read again
_known, _lock = {}, threading.Lock()


def of_section(section):
    """All collections of a Plex library: [{rk, title, count, thumb, art, sort, sort_mode, chart}]"""
    section = str(section)
    with _lock:
        at, found = _known.get(section, (0, None))
        if found is None or time.monotonic() - at > KEEP:
            mc = plex.request(f'/library/sections/{section}/collections', timeout=20)['MediaContainer']
            found = [_collection(c) for c in mc.get('Metadata', [])]
            _known[section] = (time.monotonic(), found)
        return found


def known(section):
    """The list is in memory: asking takes no time."""
    return str(section) in _known


def _collection(c):
    title, key = (c.get('title') or '').strip(), c.get('titleSort') or c.get('title') or ''
    return {'rk': c['ratingKey'], 'title': title, 'count': int(c.get('childCount') or 0), 'thumb': c.get('thumb'),
            'art': c.get('art'), 'sort': key.lstrip('!# ').upper(), 'sort_mode': c.get('collectionSort'),
            # charts and request lists are put in front of the alphabet with a '!' (Kometa and others)
            'chart': key.startswith('!')}


def of_movie(md):
    """The collections a film belongs to, the best one first. md: its Plex metadata. Charts only say how popular it is:
    they are left out."""
    names = {str(c.get('tag') or '').strip() for c in (md or {}).get('Collection') or []}
    if not names or not md.get('librarySectionID'):
        return []
    try:
        found = [c for c in of_section(md['librarySectionID']) if c['title'] in names and c['count'] > 1 and not c['chart']]
    except Exception as exc:
        log(f'collections of {md.get("ratingKey")}: {exc!r}')
        return []
    return sorted(found, key=lambda c: c['count'])


def members(rk):
    """Plex ids of everything in a collection, in its order."""
    mc = plex.request(f'/library/collections/{rk}/children', timeout=20,
                      excludeElements='Genre,Country,Director,Writer,Role,Producer,Collection,Label,Guid,Image,Media',
                      excludeFields='summary,tagline')['MediaContainer']
    return [m['ratingKey'] for m in mc.get('Metadata', [])]
