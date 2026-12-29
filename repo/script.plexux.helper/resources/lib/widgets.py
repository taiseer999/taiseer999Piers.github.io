"""PlexUX's own widget rows (plugin://script.plexux.helper/?info=...), from Kodi's database.

continue    Plex's Continue Watching (order from the server, cached: shown at once, refreshed by the service)
recent      Recently added; new episodes of one show are one entry that opens at its first new episode
released    Newest release dates
recommended Best rated titles you have not finished
unwatched / all / random / collection / hub (any Plex key that lists titles)

section=<Plex library id> limits a row to one library, type=movie|show picks one on Home.
"""
import datetime
import hashlib
import json
import marshal
import os
import random
import time
import urllib.parse

import xbmcvfs

from resources.lib import artwork
from resources.lib import rowfile
from resources.lib import store
from resources.lib import strings as S

LIMIT = 30
PLUGIN = 'plugin://script.plexux.helper/'
CACHE = 'special://profile/addon_data/script.plexux.helper/widgets/'
WAITING, WAITING_TEXT = 32280, 32281
WAITING_ART = 'special://home/addons/script.plexux.helper/resources/media/waiting.png'
GROUP_DAYS = 6          # new episodes of a show within this time are one entry (a weekly show still gets one at a time)


# ---------------------------------------------------------------- Plex keys (cached)
def cache_path(key):
    folder = xbmcvfs.translatePath(CACHE)
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, hashlib.md5(key.encode()).hexdigest() + '.json')


def cached_keys(key):
    """(rating keys, age in seconds) of a Plex list from the last answer, or (None, None)."""
    try:
        path = cache_path(key)
        with open(path, encoding='utf-8') as f:
            return json.load(f)['keys'], time.time() - os.stat(path).st_mtime
    except (OSError, ValueError, KeyError):
        return None, None


def fetch_keys(key, limit=LIMIT):
    """Ask the server; True when the list changed."""
    from resources.lib import plex
    sep = '&' if '?' in key else '?'
    # Plex keeps its answer and does not renew it when a title is removed from Continue Watching: a new address each time
    fresh = f'&plexux={time.time_ns()}' if 'continueWatching' in key else ''
    container = plex.request(f'{key}{sep}X-Plex-Container-Start=0&X-Plex-Container-Size={limit}{fresh}')['MediaContainer']
    keys = [int(m['ratingKey']) for m in container.get('Metadata') or [] if str(m.get('ratingKey', '')).isdigit()]
    if keys == cached_keys(key)[0]:
        os.utime(cache_path(key))
        return False
    _keep_keys(key, limit, keys)
    return True


def _keep_keys(key, limit, keys):
    path = cache_path(key)
    with open(path + '.tmp', 'w', encoding='utf-8') as f:
        json.dump({'key': key, 'limit': limit, 'keys': keys}, f)
    os.replace(path + '.tmp', path)


def known_keys():
    """[(key, limit)] of every cached Plex list."""
    folder = xbmcvfs.translatePath(CACHE)
    out = []
    for name in os.listdir(folder) if os.path.isdir(folder) else []:
        if name.endswith('.json'):
            try:
                with open(os.path.join(folder, name), encoding='utf-8') as f:
                    data = json.load(f)
                out.append((data['key'], data.get('limit', LIMIT)))
            except (OSError, ValueError, KeyError):
                pass
    return out


def in_continue(rating_key):
    """Is this title in Plex's Continue Watching (as of the last answer)?"""
    return bool(rating_key) and int(rating_key) in (cached_keys(continue_key(None))[0] or ())


def drop_from_continue(rating_key):
    """Take it out of the known lists, so that the rows change before the server is asked again."""
    for key, limit in known_keys():
        keys = cached_keys(key)[0] or []
        if 'continueWatching' in key and int(rating_key) in keys:
            _keep_keys(key, limit, [k for k in keys if k != int(rating_key)])


def continue_key(section):
    return f'/hubs/sections/{section}/continueWatching/items' if section else '/hubs/continueWatching/items'


# ---------------------------------------------------------------- rows
def _added(item):
    try:
        return datetime.datetime.fromisoformat(item['added'])
    except ValueError:
        return datetime.datetime.min


def group_episodes(episodes, limit):
    """Newest first. The episodes of a show that came within GROUP_DAYS become one entry: the first of them in story
    order, with the number and range of the new ones. Earlier episodes of the same season get none of their own (the
    entry opens that season), another season does."""
    groups, latest = [], {}
    window = datetime.timedelta(days=GROUP_DAYS)
    for ep in episodes:
        known = latest.setdefault(ep['show_id'], [])
        if known and _added(known[-1][0]) - _added(ep) <= window:
            known[-1].append(ep)
        elif len(groups) < limit and not any(e['season'] == ep['season'] for group in known for e in group):
            groups.append([ep])
            known.append(groups[-1])
    out = []
    for group in groups:
        # specials (season 0) are not where a show starts
        first = min(group, key=lambda e: (e['season'] == 0, e['season'], e['episode']))
        entry = dict(first)
        if len(group) > 1:
            entry['group'] = sorted((e['season'], e['episode']) for e in group)
            entry['group_new'] = sum(not e['playcount'] for e in group)
        out.append(entry)
    return out


def recent(db, section, kind, limit):
    items = []
    if kind in (None, 'movie'):
        join, args = store.in_section(store.MOVIE, section)
        items += store.movies(db, join, args, 'ORDER BY v.dateAdded DESC, v.idMovie DESC', limit)
    if kind in (None, 'show'):
        join, args = store.in_section(store.EPISODE, section)
        rows = store.episodes(db, join, args, 'ORDER BY v.dateAdded DESC, v.idEpisode DESC', 600)
        items += group_episodes(rows, limit)
    return sorted(items, key=lambda i: i['added'], reverse=True)[:limit] if kind is None else items


def released(db, section, kind, limit):
    today = datetime.date.today().isoformat()
    if kind == 'show':
        join, args = store.in_section(store.EPISODE, section)
        rows = store.episodes(db, join + "WHERE v.c05 <= ? AND v.c05 != '' ", (*args, today), 'ORDER BY v.c05 DESC', 300)
        return group_episodes([dict(r, added=r['premiered']) for r in rows], limit)
    join, args = store.in_section(store.MOVIE, section)
    return store.movies(db, join + "WHERE v.premiered <= ? AND v.premiered != '' ", (*args, today),
                        'ORDER BY v.premiered DESC', limit)


def titles(db, section, kind, limit, where, order):
    kind = store.SHOW if kind == 'show' else store.MOVIE
    join, args = store.in_section(kind, section)
    return (store.shows if kind == store.SHOW else store.movies)(db, join + where, args, order, limit)


def unfinished(kind):
    return 'WHERE v.watchedcount < v.totalCount ' if kind == 'show' else 'WHERE COALESCE(v.playCount, 0) = 0 '


def recommended(db, section, kind, limit):
    """The best rated unfinished titles, a different choice every day (not on every refresh)."""
    pool = titles(db, section, kind, limit * 4, unfinished(kind) + 'AND v.rating >= 7 ', 'ORDER BY v.rating DESC')
    chosen = random.Random(f'{datetime.date.today()}{section}{kind}').sample(pool, min(limit, len(pool)))
    return sorted(chosen, key=lambda i: -i['rating'])


def shuffled(db, section, kind, limit):
    kind_ = store.SHOW if kind == 'show' else store.MOVIE
    column = 'idShow' if kind == 'show' else 'idMovie'
    join, args = store.in_section(kind_, section)
    ids = [r[0] for r in db.execute(f'SELECT v.{column} FROM {"tvshow" if kind == "show" else "movie"} v {join}', args)]
    ids = random.Random(f'{datetime.datetime.now():%Y%m%d%H}{section}').sample(ids, min(limit, len(ids)))
    if not ids:
        return []
    items = (store.shows if kind == 'show' else store.movies)(
        db, f'WHERE v.{column} IN ({",".join("?" * len(ids))})', tuple(ids), limit=limit)
    return sorted(items, key=lambda i: ids.index(i['id']))


def section_kind(db, section):
    return next((kind for sid, _, kind in store.sections(db) if str(sid) == str(section)), None)


def load(params):
    """Items (store dictionaries with art) of one widget row."""
    info, section = params.get('info'), params.get('section')
    limit = max(1, min(int(params.get('limit') or LIMIT), 200))
    keys = None
    if info in ('continue', 'collection', 'hub'):
        key = {'continue': continue_key(section), 'collection': f"/library/collections/{params.get('key')}/children",
               'hub': params.get('key')}[info]
        keys, _ = cached_keys(key)
        if keys is None:             # first time: wait for the server once
            fetch_keys(key, limit)
            keys, _ = cached_keys(key)
    with store.connect() as db:
        kind = params.get('type') or (section_kind(db, section) if section else None)
        if keys is not None:
            items = store.by_plex_ids(db, keys[:limit])
        elif info == 'recent':
            items = recent(db, section, kind, limit)
        elif info == 'released':
            items = released(db, section, kind, limit)
        elif info == 'recommended':
            items = recommended(db, section, kind, limit)
        elif info == 'unwatched':
            items = titles(db, section, kind, limit, unfinished(kind), 'ORDER BY v.dateAdded DESC')
        elif info == 'all':
            items = titles(db, section, kind, limit, '', 'ORDER BY %s COLLATE NOCASE' % (
                "COALESCE(NULLIF(v.c15, ''), v.c00)" if kind == 'show' else "COALESCE(NULLIF(v.c10, ''), v.c00)"))
        elif info == 'random':
            items = shuffled(db, section, kind, limit)
        else:
            items = []
        store.add_plots(db, items)
        texts = season_texts() if any(i.get('season_key') for i in items) else {}
        for item in items:
            item['plot'] = texts.get(str(item.get('season_key'))) or item['plot']
        return store.add_art(db, items)


# ---------------------------------------------------------------- texts of whole seasons (Kodi has none)
def _texts_path():
    return xbmcvfs.translatePath(CACHE) + 'season_texts'


def season_texts():
    """{Plex id of a season: its text, '' when Plex has none}"""
    try:
        with open(_texts_path(), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def fetch_season_texts():
    """Ask Plex for the seasons that are new as a whole. True when there is a text no row shows yet."""
    from resources.lib import plex
    from resources.lib import texts
    known, wanted, language = season_texts(), [], texts.language()
    if known.pop('language', '') != language:
        known = {}
    for query in menu_queries():
        if dict(urllib.parse.parse_qsl(query)).get('info') in ('recent', 'released'):
            wanted += [dict(e[4]).get('plexux_season') for e in rowfile.read(query) or ()]
    wanted = [key for key in dict.fromkeys(wanted) if key]
    missing = [key for key in wanted if key not in known]
    if not missing:
        return False
    found = plex.request('/library/metadata/' + ','.join(missing))['MediaContainer'].get('Metadata') or []
    other = texts.summaries([m.get('guid') for m in found])
    new = {str(m['ratingKey']): (other.get(m.get('guid')) or m.get('summary') or '').strip() for m in found}
    known = {key: known[key] if key in known else new.get(key, '') for key in wanted}
    if language:
        known['language'] = language
    with open(_texts_path() + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(known, f)
    os.replace(_texts_path() + '.tmp', _texts_path())
    return any(new.values())


# ---------------------------------------------------------------- the info line (same as on the detail pages)
SEP = '  ·  '


def minutes(seconds):
    """'2 h 3 m' / '24 m', as on the detail pages."""
    total = round(seconds / 60)
    return f'{total // 60} h {total % 60} m' if total >= 60 else f'{total} m'


def group_range(numbers):
    """'S2 E1-8', 'S1 E9 - S2 E3', or just the seasons for several of them."""
    (s1, e1), (s2, e2) = numbers[0], numbers[-1]
    if s1 == s2:
        single = sorted({e for _, e in numbers})
        if len(single) <= 4 and e2 - e1 >= len(single):       # E6, 8, 11: a range would promise more than there is
            return f'S{s1} E' + ', '.join(str(e) for e in single)
        return f'S{s1} E{e1}' if e1 == e2 else f'S{s1} E{e1}–{e2}'
    return f'S{s1}–{s2}'


def info_line(item):
    date = S.month_year(item['premiered']) if len(item.get('premiered') or '') >= 7 else (item.get('premiered') or '')[:4]
    if item.get('group'):
        parts = [group_range(item['group']), S.get(S.NEW_EPISODES, len(item['group'])), item['mpaa']]
    elif item['type'] == store.EPISODE:
        parts = [f"S{item['season']} E{item['episode']}", item['title'], date, item['runtime'] and minutes(item['runtime'])]
    elif item['type'] == store.SHOW:
        parts = [date, S.get(S.ONE_SEASON) if item['seasons'] == 1 else S.get(S.N_SEASONS, item['seasons'])
                 if item['seasons'] else '', item['mpaa']]
    else:
        parts = [date, item['runtime'] and minutes(item['runtime']), item['mpaa']]
    position, total = item['resume']
    if position and total and not item.get('group'):
        parts.append(S.get(S.LEFT, minutes(total - position)))
    return SEP.join(str(p) for p in parts if p)


# ---------------------------------------------------------------- list items
def entry(item):
    """Plain values of everything the skin and PlexUX read from a list item (see rowfile.list_item)."""
    kind, group = item['type'], item.get('group')
    title = item['show'] if kind == store.EPISODE else item['title']
    properties = {'plexux_info': info_line(item)}
    if group:
        properties['plexux_group'] = S.get(S.N_EPISODES, len(group))      # the badge on the tile
        if item.get('season_key'):
            properties['plexux_season'] = str(item['season_key'])
    info = [('setMediaType', kind), ('setDbId', item['id']), ('setTitle', title if group else item['title']),
            ('setPlot', item['plot']), ('setMpaa', item['mpaa']), ('setGenres', list(item['genre'])),
            ('setStudios', list(item['studio'])), ('setRating', float(item['rating'])),
            ('setUserRating', int(item['userrating'])), ('setPremiered', item['premiered']),
            ('setSortTitle', item.get('sort') or title)]
    if item['premiered'][:4].isdigit():
        info.append(('setYear', int(item['premiered'][:4])))
    folder, resume = kind == store.SHOW, None
    if folder:
        info.append(('setPlaycount', item['playcount']))
        properties.update({'TotalEpisodes': str(item['episodes']), 'WatchedEpisodes': str(item['watched']),
                           'UnWatchedEpisodes': str(max(item['episodes'] - item['watched'], 0)),
                           'TotalSeasons': str(item['seasons'])})
    else:
        properties['IsPlayable'] = 'true'
        info.append(('setDuration', item['runtime']))
        if kind == store.EPISODE:
            info += [('setTvShowTitle', item['show']), ('setSeason', item['season']), ('setEpisode', item['episode'])]
        else:
            info += [('setTagLine', item['tagline']), ('setTrailer', item['trailer']),
                     ('setDirectors', list(item['director']))]
        # several new episodes: watched only when all of them are, no progress bar of the first one
        info.append(('setPlaycount', int(not item['group_new']) if group else item['playcount']))
        position, total = item['resume']
        if position and not group:
            resume = (position, total)
    art = {k: v for k, v in item['art'].items() if v}
    for made, url in pictures(item):
        art['plexux_' + made] = artwork.ready(made, url)
    return item['path'], folder, title, art, properties, info, resume


def pictures(item):
    """[(kind, artwork url)] of what the hub shows of this title above the rows (see artwork.py)."""
    art = item['art']
    return ((artwork.BLUR, art.get('fanart') or art.get('tvshow.fanart') or ''),
            (artwork.LOGO, art.get('clearlogo') or art.get('tvshow.clearlogo') or ''))


def list_item(item):
    return rowfile.list_item(entry(item))


def waiting(params):
    """A page whose library PlexKodiConnect has not read yet was black, without a word. Its first row says it."""
    if params.get('info') != 'recent' or not params.get('section'):
        return []
    title = S.get(WAITING)
    return [('', False, title, {'poster': WAITING_ART, 'thumb': WAITING_ART}, {'plexux_hint': '1'}, [('setTitle', title), ('setPlot', S.get(WAITING_TEXT))], None)]


# ---------------------------------------------------------------- ready-made rows (see rowfile.py)
def write_row(query, quick=False):
    """Build a row and write it down. (entries, True when it differs from the one before)"""
    params = dict(urllib.parse.parse_qsl(query))
    items, path = load(params), rowfile.path(query)
    if os.path.exists(path) and not quick:      # the old row stays on the screen until the new one is complete
        artwork.make([picture for item in items for picture in pictures(item)])
    entries = [entry(item) for item in items] or waiting(params)
    data = marshal.dumps([rowfile.FORMAT, query, entries])
    try:
        with open(path, 'rb') as f:
            if f.read() == data:
                return entries, False
    except OSError:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.tmp', 'wb') as f:
        f.write(data)
    os.replace(path + '.tmp', path)
    return entries, True


def menu_queries():
    """The PlexUX rows of all pages, Home first."""
    from resources.lib import setup
    folder, out = setup.nodes(), []
    names = sorted((n for n in os.listdir(folder) if n.endswith('widgets.json')), key=lambda n: 'homewidgets' not in n)
    for name in names:
        with open(os.path.join(folder, name), encoding='utf-8') as f:
            rows = json.load(f)
        for row in rows if isinstance(rows, list) else []:
            path = row.get('path') or ''
            if path.startswith(PLUGIN) and row.get('disabled') != 'True':
                query = rowfile.clean(path[len(PLUGIN):])
                if query and query not in out:
                    out.append(query)
    return out


def row_entries():
    """The titles of all rows, the ones being watched first."""
    queries = sorted(menu_queries(), key=lambda q: 'info=continue' not in q)
    return [e for query in queries for e in rowfile.read(query) or ()]


def write_rows(wanted, quick=False):
    """Refresh the rows `wanted(info)` is true for. (at least one changed, at least one is there for the first time:
    such a row is written at once, its pictures come with the next call)"""
    changed = new = False
    for query in menu_queries():
        if wanted(dict(urllib.parse.parse_qsl(query)).get('info')):
            new = new or not os.path.exists(rowfile.path(query))
            changed = write_row(query, quick)[1] or changed
    return changed, new


def tidy_rows():
    """Forget rows that are in no menu any more."""
    keep = {os.path.basename(rowfile.path(q)) for q in menu_queries()}
    folder = xbmcvfs.translatePath(rowfile.FOLDER)
    for name in os.listdir(folder) if os.path.isdir(folder) else []:
        if name not in keep:
            os.remove(os.path.join(folder, name))
