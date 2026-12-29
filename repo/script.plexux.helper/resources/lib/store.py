"""Read-only access to Kodi's video database and PlexKodiConnect's id table.

Kodi's JSON-RPC reads the cast of every title and answers a widget in 0.5-2 s on the box; the same rows straight
from SQLite take a few milliseconds. PlexKodiConnect itself writes these local databases, so they are always there.
Nothing here writes: connections are opened with mode=ro.
"""
import json
import contextlib
import glob
import os
import re
import sqlite3

import xbmcvfs

MOVIE, SHOW, SEASON, EPISODE = 'movie', 'tvshow', 'season', 'episode'
_paths = {}


def _database(prefix):
    """Newest <prefix><n>.db (Kodi leaves the older versions behind)."""
    if prefix not in _paths:
        folder = xbmcvfs.translatePath('special://database/')
        found = [(int(m.group(1) or 0), p) for p in glob.glob(os.path.join(folder, prefix + '*.db'))
                 for m in [re.fullmatch(re.escape(prefix) + r'(\d*)\.db', os.path.basename(p))] if m]
        if not found:
            raise FileNotFoundError(f'{prefix}*.db in {folder}')
        _paths[prefix] = max(found)[1]
    return _paths[prefix]


def _open():
    db = sqlite3.connect(f'file:{_database("MyVideos")}?mode=ro', uri=True, timeout=5, check_same_thread=False)
    db.row_factory = sqlite3.Row
    with contextlib.suppress(FileNotFoundError):
        db.execute('ATTACH DATABASE ? AS plex', (f'file:{_database("plex")}?mode=ro',))
    return db


_idle = []                       # open connections nobody uses: opening one costs more (20 ms) than most queries


@contextlib.contextmanager
def connect():
    """Kodi's video database with PlexKodiConnect's ids attached as `plex`."""
    try:
        db = _idle.pop()
    except IndexError:
        db = _open()
    try:
        yield db
    except BaseException:
        db.close()               # whatever went wrong, start with a fresh one
        raise
    if len(_idle) < 3:
        _idle.append(db)
    else:
        db.close()


def _marks(values):
    return ','.join('?' * len(values))


def sections(db):
    """[(id, name, 'movie'|'show')] of the synced Plex libraries, in Plex's order."""
    return [(r['section_id'], r['section_name'], r['plex_type']) for r in db.execute(
        "SELECT section_id, section_name, plex_type FROM plex.sections WHERE sync_to_kodi = 1 "
        "AND plex_type IN ('movie', 'show') ORDER BY section_id")]


def _split(value):
    return [x for x in (value or '').split(' / ') if x]


def _path(row):
    name = row['strFileName'] or ''
    return name if '://' in name else (row['strPath'] or '') + name


MOVIE_COLUMNS = ('SELECT v.idMovie, v.idFile, v.c00, v.c01, v.c03, v.c10, v.c11, v.c12, v.c14, v.c15, v.c16, v.c18, v.c19, '
                 'v.userrating, v.premiered, v.strFileName, v.strPath, v.playCount, v.dateAdded, v.resumeTimeInSeconds, '
                 'v.totalTimeInSeconds, v.rating FROM movie_view v ')
SHOW_COLUMNS = ('SELECT v.idShow, v.c00, v.c01, v.c05, v.c08, v.c13, v.c14, v.c15, v.userrating, v.totalCount, '
                'v.watchedcount, v.totalSeasons, v.rating, v.dateAdded FROM tvshow_view v ')
EPISODE_COLUMNS = ('SELECT v.idEpisode, v.idFile, v.idShow, v.idSeason, v.c00, v.c01, v.c05, v.c09, v.c12, v.c13, '
                   'v.userrating, v.strFileName, v.strPath, v.playCount, v.dateAdded, v.strTitle, v.genre, v.studio, '
                   'v.mpaa, v.resumeTimeInSeconds, v.totalTimeInSeconds, v.rating FROM episode_view v ')


def _movie(r):
    return {'type': MOVIE, 'id': r['idMovie'], 'file_id': r['idFile'], 'title': r['c00'] or '', 'plot': r['c01'] or '',
            'tagline': r['c03'] or '', 'sort': r['c10'] or r['c00'] or '', 'runtime': int(r['c11'] or 0),
            'mpaa': r['c12'] or '', 'genre': _split(r['c14']), 'director': _split(r['c15']),
            'original': r['c16'] or '', 'studio': _split(r['c18']), 'trailer': r['c19'] or '',
            'userrating': r['userrating'] or 0, 'premiered': r['premiered'] or '', 'path': _path(r),
            'playcount': r['playCount'] or 0, 'added': r['dateAdded'] or '',
            'resume': (r['resumeTimeInSeconds'] or 0, r['totalTimeInSeconds'] or 0), 'rating': r['rating'] or 0}


def _show(r):
    return {'type': SHOW, 'id': r['idShow'], 'title': r['c00'] or '', 'plot': r['c01'] or '',
            'sort': r['c15'] or r['c00'] or '', 'mpaa': r['c13'] or '', 'genre': _split(r['c08']),
            'studio': _split(r['c14']), 'userrating': r['userrating'] or 0, 'premiered': r['c05'] or '',
            'episodes': r['totalCount'] or 0, 'watched': r['watchedcount'] or 0, 'seasons': r['totalSeasons'] or 0,
            'playcount': int(bool(r['totalCount']) and (r['watchedcount'] or 0) >= r['totalCount']),
            'rating': r['rating'] or 0, 'added': r['dateAdded'] or '', 'path': f"videodb://tvshows/titles/{r['idShow']}/",
            'resume': (0, 0)}


def _episode(r):
    return {'type': EPISODE, 'id': r['idEpisode'], 'file_id': r['idFile'], 'show_id': r['idShow'],
            'season_id': r['idSeason'], 'title': r['c00'] or '', 'plot': r['c01'] or '', 'premiered': r['c05'] or '',
            'runtime': int(r['c09'] or 0), 'season': int(r['c12'] or 0), 'episode': int(r['c13'] or 0),
            'userrating': r['userrating'] or 0, 'path': _path(r), 'playcount': r['playCount'] or 0,
            'added': r['dateAdded'] or '', 'show': r['strTitle'] or '', 'genre': _split(r['genre']),
            'studio': _split(r['studio']), 'mpaa': r['mpaa'] or '',
            'resume': (r['resumeTimeInSeconds'] or 0, r['totalTimeInSeconds'] or 0), 'rating': r['rating'] or 0}


def movies(db, where='', args=(), order='', limit=30):
    return [_movie(r) for r in db.execute(f'{MOVIE_COLUMNS}{where} {order} LIMIT ?', (*args, limit))]


def shows(db, where='', args=(), order='', limit=30):
    return [_show(r) for r in db.execute(f'{SHOW_COLUMNS}{where} {order} LIMIT ?', (*args, limit))]


def episodes(db, where='', args=(), order='', limit=30):
    return [_episode(r) for r in db.execute(f'{EPISODE_COLUMNS}{where} {order} LIMIT ?', (*args, limit))]


def by_ids(db, kind, ids):
    """{id: item} of these titles. Kodi's view of the shows counts the episodes of every show (70 ms), this only theirs."""
    ids, marks = tuple(ids), _marks(ids)
    if not ids:
        return {}
    if kind != SHOW:
        loader, column = {MOVIE: (movies, 'idMovie'), EPISODE: (episodes, 'idEpisode')}[kind]
        return {i['id']: i for i in loader(db, f'WHERE v.{column} IN ({marks})', ids, limit=len(ids))}
    return {r['idShow']: _show(r) for r in db.execute(
        'WITH n AS (SELECT e.idShow, COUNT(*) AS totalCount, COUNT(f.playCount) AS watchedcount, '
        'COUNT(DISTINCT e.c12) AS totalSeasons, MAX(f.dateAdded) AS dateAdded FROM episode e '
        f'JOIN files f ON f.idFile = e.idFile WHERE e.idShow IN ({marks}) GROUP BY e.idShow) '
        'SELECT v.idShow, v.c00, v.c01, v.c05, v.c08, v.c13, v.c14, v.c15, v.userrating, n.totalCount, n.watchedcount, '
        'n.totalSeasons, r.rating, n.dateAdded FROM tvshow v LEFT JOIN n ON n.idShow = v.idShow '
        f'LEFT JOIN rating r ON r.rating_id = v.c04 WHERE v.idShow IN ({marks})', ids + ids)}


def in_section(kind, section):
    """(' JOIN ...', args) limiting a query to one Plex library (all of them without one)."""
    if not section:
        return '', ()
    table, column = {MOVIE: ('movie', 'idMovie'), SHOW: ('show', 'idShow'), EPISODE: ('episode', 'idEpisode')}[kind]
    return f'JOIN plex.{table} p ON p.kodi_id = v.{column} AND p.section_id = ? ', (int(section),)


def by_plex_ids(db, plex_ids):
    """Library items for Plex rating keys, in the same order; keys that are not synced to Kodi are left out."""
    plex_ids = [int(p) for p in plex_ids]
    if not plex_ids:
        return []
    marks, found = _marks(plex_ids), {}
    for kind, table in ((MOVIE, 'movie'), (SHOW, 'show'), (EPISODE, 'episode')):
        ids = {r['kodi_id']: r['plex_id'] for r in db.execute(
            f'SELECT plex_id, kodi_id FROM plex.{table} WHERE plex_id IN ({marks})', plex_ids)}
        for kodi_id, item in by_ids(db, kind, ids).items():
            found[ids[kodi_id]] = item
    # new seasons are single entries in Plex's hubs: open them at their first episode
    missing = [p for p in plex_ids if p not in found]
    if missing:
        for r in db.execute(f'SELECT s.plex_id, (SELECT e.kodi_id FROM plex.episode e JOIN episode k ON '
                            f'k.idEpisode = e.kodi_id WHERE e.season_id = s.plex_id ORDER BY CAST(k.c13 AS INTEGER) '
                            f'LIMIT 1) AS first FROM plex.season s WHERE s.plex_id IN ({_marks(missing)})', missing):
            if r['first']:
                found[r['plex_id']] = episodes(db, 'WHERE v.idEpisode = ?', (r['first'],), limit=1)[0]
    return [found[p] for p in plex_ids if p in found]


def add_art(db, items):
    """item['art'] for every item; episodes also carry their show's (and season's) pictures."""
    wanted = {}
    for item in items:
        wanted.setdefault(item['type'], set()).add(item['id'])
        if item['type'] == EPISODE:
            wanted.setdefault(SHOW, set()).add(item['show_id'])
            wanted.setdefault(SEASON, set()).add(item['season_id'])
    art = {}
    for kind, ids in wanted.items():
        for r in db.execute(f'SELECT media_id, type, url FROM art WHERE media_type = ? AND media_id IN ({_marks(ids)})',
                            (kind, *ids)):
            art.setdefault((kind, r['media_id']), {})[r['type']] = r['url']
    for item in items:
        own = art.get((item['type'], item['id']), {})
        if item['type'] == EPISODE:
            show, season = art.get((SHOW, item['show_id']), {}), art.get((SEASON, item['season_id']), {})
            out = {f'tvshow.{k}': v for k, v in show.items()}
            out.update({f'season.{k}': v for k, v in season.items()})
            out.update(own)
            for k in ('poster', 'clearlogo', 'fanart', 'landscape', 'banner', 'clearart'):
                if show.get(k):
                    out.setdefault(k, show[k])
            out['fanart'] = show.get('fanart') or own.get('fanart') or ''
            item['art'] = out
        else:
            item['art'] = dict(own)
            item['art'].setdefault('thumb', own.get('poster', ''))
    return items


# ---------------------------------------------------------------- whole titles for the detail pages
# The dictionaries have the names of Kodi's JSON-RPC (VideoLibrary.Get...Details), which waits for a drawn frame with
# every answer; ops.py falls back to it. Pictures are plain addresses like on the hubs: Kodi keeps one texture for both.
def _art(db, kind, ids):
    out = {}
    for r in db.execute(f'SELECT media_id, type, url FROM art WHERE media_type = ? AND media_id IN ({_marks(ids)})',
                        (kind, *ids)):
        if r['url']:
            out.setdefault(r['media_id'], {})[r['type']] = r['url']
    return out


def _ratings(db, kind, ids):
    out = {}
    for r in db.execute(f'SELECT rating_id, media_id, rating_type, rating, votes FROM rating WHERE media_type = ? '
                        f'AND media_id IN ({_marks(ids)})', (kind, *ids)):
        out.setdefault(r['media_id'], {})[r['rating_type']] = {'rating': r['rating'], 'votes': r['votes'], 'id': r['rating_id']}
    return out


def _streams(db, file_ids):
    # one answer instead of a row per stream (thousands for a long season): Python gives up its lock for every row and
    # has to queue for it again
    out = {i: {'video': [], 'audio': [], 'subtitle': []} for i in file_ids}
    rows = db.execute(
        "SELECT json_group_array(json_array(idFile, iStreamType, COALESCE(strVideoCodec, strAudioCodec, ''), iVideoWidth, "
        "iVideoHeight, strHdrType, iAudioChannels, COALESCE(strAudioLanguage, strSubtitleLanguage, ''))) FROM "
        f'(SELECT * FROM streamdetails WHERE idFile IN ({_marks(file_ids)}) ORDER BY rowid)', tuple(file_ids)).fetchone()[0]
    for file_id, kind, codec, width, height, hdr, channels, language in json.loads(rows):
        if kind == 0:
            out[file_id]['video'].append({'codec': codec, 'width': width or 0, 'height': height or 0, 'hdrtype': hdr or ''})
        elif kind == 1:
            out[file_id]['audio'].append({'codec': codec, 'channels': channels or 0, 'language': language})
        else:
            out[file_id]['subtitle'].append({'language': language})
    return out


def _cast(db, kind, media_id):
    return [{'name': r['name'], 'role': r['role'] or '', 'thumbnail': r['url'] or ''} for r in db.execute(
        "SELECT a.name, l.role, t.url FROM actor_link l JOIN actor a ON a.actor_id = l.actor_id LEFT JOIN art t ON "
        "t.media_id = a.actor_id AND t.media_type = 'actor' AND t.type = 'thumb' WHERE l.media_id = ? AND l.media_type = ? "
        'ORDER BY l.cast_order', (media_id, kind))]


def _year(date):
    return int(date[:4]) if date and date[:4].isdigit() else 0


def _named_ratings(found, default):
    return {name: {'rating': r['rating'], 'votes': r['votes'], 'default': str(r['id']) == str(default)}
            for name, r in found.items()}


def _resume(r):
    return {'position': r['resumeTimeInSeconds'] or 0, 'total': r['totalTimeInSeconds'] or 0}


def movie_details(db, movie_id):
    r = db.execute('SELECT v.*, v.idSet AS setid FROM movie_view v WHERE v.idMovie = ?', (movie_id,)).fetchone()
    if not r:
        return {}
    return {'movieid': movie_id, 'title': r['c00'] or '', 'label': r['c00'] or '', 'plot': r['c01'] or '',
            'year': _year(r['premiered']), 'premiered': r['premiered'] or '', 'runtime': int(r['c11'] or 0),
            'mpaa': r['c12'] or '', 'genre': _split(r['c14']), 'director': _split(r['c15']), 'trailer': r['c19'] or '',
            'rating': r['rating'] or 0, 'ratings': _named_ratings(_ratings(db, MOVIE, [movie_id]).get(movie_id, {}), r['c05']),
            'userrating': r['userrating'] or 0, 'playcount': r['playCount'] or 0, 'resume': _resume(r), 'file': _path(r),
            'streamdetails': _streams(db, [r['idFile']])[r['idFile']], 'cast': _cast(db, MOVIE, movie_id),
            'art': _art(db, MOVIE, [movie_id]).get(movie_id, {}), 'setid': r['setid'] or 0, 'set': r['strSet'] or ''}


def show_details(db, show_id):
    item = by_ids(db, SHOW, [show_id]).get(show_id)
    if not item:
        return {}
    r = db.execute('SELECT t.c04, p.strPath FROM tvshow t LEFT JOIN tvshowlinkpath l ON l.idShow = t.idShow '
                   'LEFT JOIN path p ON p.idPath = l.idPath WHERE t.idShow = ? ORDER BY l.idPath LIMIT 1', (show_id,)).fetchone()
    return {'tvshowid': show_id, 'title': item['title'], 'label': item['title'], 'plot': item['plot'],
            'year': _year(item['premiered']), 'mpaa': item['mpaa'], 'genre': item['genre'], 'rating': item['rating'],
            'ratings': _named_ratings(_ratings(db, SHOW, [show_id]).get(show_id, {}), r['c04']),
            'userrating': item['userrating'], 'episode': item['episodes'], 'watchedepisodes': item['watched'],
            'season': item['seasons'], 'file': r['strPath'] or '', 'cast': _cast(db, SHOW, show_id),
            'art': _art(db, SHOW, [show_id]).get(show_id, {})}


def season_list(db, show_id):
    rows = db.execute(
        'SELECT s.idSeason, s.season, COUNT(e.idEpisode) AS episodes, COUNT(f.playCount) AS watched FROM seasons s '
        'JOIN episode e ON e.idShow = s.idShow AND CAST(e.c12 AS INTEGER) = s.season JOIN files f ON f.idFile = e.idFile '
        'WHERE s.idShow = ? GROUP BY s.idSeason ORDER BY s.season', (show_id,)).fetchall()
    art = _art(db, SEASON, [r['idSeason'] for r in rows])
    return [{'seasonid': r['idSeason'], 'season': r['season'], 'episode': r['episodes'], 'watchedepisodes': r['watched'],
             'art': art.get(r['idSeason'], {})} for r in rows]


def season_details(db, season_id):
    r = db.execute('SELECT s.idShow, s.season, t.c00 FROM seasons s JOIN tvshow t ON t.idShow = s.idShow WHERE s.idSeason = ?',
                   (season_id,)).fetchone()
    own = next((s for s in season_list(db, r['idShow']) if s['season'] == r['season']), None) if r else None
    return dict(own, tvshowid=r['idShow'], showtitle=r['c00'] or '') if own else {}


def episode_details(db, where, args):
    """Whole episodes, in story order."""
    rows = db.execute('SELECT v.* FROM episode_view v WHERE ' + where +
                      ' ORDER BY CAST(v.c12 AS INTEGER), CAST(v.c13 AS INTEGER), v.idEpisode', args).fetchall()
    if not rows:
        return []
    ids = [r['idEpisode'] for r in rows]
    art, ratings = _art(db, EPISODE, ids), _ratings(db, EPISODE, ids)
    show_art, streams = _art(db, SHOW, list({r['idShow'] for r in rows})), _streams(db, [r['idFile'] for r in rows])
    return [{'episodeid': r['idEpisode'], 'tvshowid': r['idShow'], 'title': r['c00'] or '', 'label': r['c00'] or '',
             'plot': r['c01'] or '', 'firstaired': r['c05'] or '', 'runtime': int(r['c09'] or 0),
             'director': _split(r['c10']), 'season': int(r['c12'] or 0), 'episode': int(r['c13'] or 0),
             'rating': r['rating'] or 0, 'ratings': _named_ratings(ratings.get(r['idEpisode'], {}), r['c03']),
             'userrating': r['userrating'] or 0, 'playcount': r['playCount'] or 0, 'resume': _resume(r), 'file': _path(r),
             'streamdetails': streams[r['idFile']], 'showtitle': r['strTitle'] or '',
             'art': {**{f'tvshow.{k}': v for k, v in show_art.get(r['idShow'], {}).items()}, **art.get(r['idEpisode'], {})}}
            for r in rows]


def add_plots(db, items):
    """Texts for episodes that stand for several new ones ('group') or have none. item['season_key']: Plex's id of the
    season when the whole of it is new. Its text is the best one (see widgets.season_text), else the first episode's
    own, else the show's."""
    for item in items:
        if item['type'] != EPISODE:
            continue
        numbers = item.get('group') or ()
        if len(numbers) > 1 and numbers[0][0] == numbers[-1][0] > 0:
            there = db.execute('SELECT COUNT(DISTINCT c13) FROM episode WHERE idShow = ? AND idSeason = ?',
                               (item['show_id'], item['season_id'])).fetchone()[0]
            if len(set(numbers)) >= there:
                key = db.execute('SELECT plex_id FROM plex.season WHERE kodi_id = ?', (item['season_id'],)).fetchone()
                item['season_key'] = key[0] if key else None
        if not item['plot']:
            show = db.execute('SELECT c01 FROM tvshow WHERE idShow = ?', (item['show_id'],)).fetchone()
            item['plot'] = (show[0] if show else '') or ''
    return items


def progress(db, show_id):
    """What picks the next episode: every episode of a show with its state, nothing else."""
    return [{'episodeid': r[0], 'season': int(r[1] or 0), 'episode': int(r[2] or 0), 'playcount': r[3] or 0,
             'resume': {'position': r[4] or 0, 'total': r[5] or 0}} for r in db.execute(
        'SELECT e.idEpisode, e.c12, e.c13, f.playCount, b.timeInSeconds, b.totalTimeInSeconds FROM episode e '
        'JOIN files f ON f.idFile = e.idFile LEFT JOIN bookmark b ON b.idFile = e.idFile AND b.type = 1 WHERE e.idShow = ? '
        'ORDER BY CAST(e.c12 AS INTEGER), CAST(e.c13 AS INTEGER), e.idEpisode', (show_id,))]


def next_episode(db, show_id):
    """The episode under way, else the first unwatched one (no Specials), else the first one; None without episodes."""
    r = db.execute(
        'SELECT e.idEpisode, e.c12, e.c13, f.playCount, b.timeInSeconds, b.totalTimeInSeconds FROM episode e '
        'JOIN files f ON f.idFile = e.idFile LEFT JOIN bookmark b ON b.idFile = e.idFile AND b.type = 1 WHERE e.idShow = ? '
        'ORDER BY COALESCE(b.timeInSeconds, 0) > 0 DESC, (COALESCE(b.timeInSeconds, 0) = 0 AND COALESCE(f.playCount, 0) = 0 '
        'AND CAST(e.c12 AS INTEGER) > 0) DESC, CAST(e.c12 AS INTEGER) = 0, CAST(e.c12 AS INTEGER), CAST(e.c13 AS INTEGER) '
        'LIMIT 1', (show_id,)).fetchone()
    return {'episodeid': r[0], 'season': int(r[1] or 0), 'episode': int(r[2] or 0), 'playcount': r[3] or 0,
            'resume': {'position': r[4] or 0, 'total': r[5] or 0}} if r else None


def collection(db, set_id):
    """(name, its movies in story order)"""
    name = db.execute('SELECT strSet FROM sets WHERE idSet = ?', (set_id,)).fetchone()
    return (name[0] if name else ''), add_art(db, movies(db, 'WHERE v.idSet = ?', (set_id,), 'ORDER BY v.premiered', 200))


def movies_by_plex_ids(db, keys):
    return [i for i in add_art(db, by_plex_ids(db, keys)) if i['type'] == MOVIE]
