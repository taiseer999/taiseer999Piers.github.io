"""Keeps Kodi's user ratings equal to the Plex ones (PlexKodiConnect does not sync them).

Arctic Fuse's hub info line shows ListItem.UserRating as stars; on the Plex tab hubs that is the only rating
shown, so it must be the user's Plex rating (0-10, half stars) - and empty when the title is not rated.
"""
import re

import xbmc

from resources.lib import plex
from resources.lib.actions import jsonrpc, log

KINDS = {'movie': ('VideoLibrary.GetMovies', 'movies', 'movieid', 'VideoLibrary.SetMovieDetails', 1),
         'show': ('VideoLibrary.GetTVShows', 'tvshows', 'tvshowid', 'VideoLibrary.SetTVShowDetails', 2)}


def plex_ratings():
    """{(plex type, ratingKey): rating 1-10} over all movie/show sections."""
    out = {}
    for d in plex.request('/library/sections')['MediaContainer'].get('Directory', []):
        if d['type'] not in KINDS:
            continue
        mc = plex.request(f"/library/sections/{d['key']}/all", timeout=30, type=KINDS[d['type']][4],
                          excludeElements='Genre,Country,Director,Writer,Role,Producer,Collection,Label,Guid,Image,Media',
                          excludeFields='summary,tagline', **{'userRating>>': 0.5})['MediaContainer']
        for m in mc.get('Metadata', []):
            out[(d['type'], m['ratingKey'])] = int(round(float(m.get('userRating') or 0)))
    return out


def sync():
    rated = plex_ratings()
    changed = 0
    for kind, (getter, key, idkey, setter, _) in KINDS.items():
        for item in jsonrpc(getter, properties=['file', 'userrating']).get(key) or []:
            f = item.get('file') or ''
            m = re.search(r'plex_id=(\d+)', f) if kind == 'movie' else re.search(r'\.tvshows/(\d+)/', f)
            if not m:
                continue
            want = rated.get((kind, m.group(1)), 0)
            if want != (item.get('userrating') or 0):
                jsonrpc(setter, **{idkey: item[idkey], 'userrating': want})
                changed += 1
    log(f'ratings synced from Plex: {len(rated)} rated, {changed} updated in Kodi')


def sync_forever():
    mon = xbmc.Monitor()
    if mon.waitForAbort(60):          # let PlexKodiConnect start first
        return
    while not mon.abortRequested():
        try:
            sync()
        except Exception as exc:
            log(f'ratings sync: {exc!r}', xbmc.LOGWARNING)
        if mon.waitForAbort(1800):
            return
