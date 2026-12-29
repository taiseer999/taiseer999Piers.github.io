"""Localised UI strings (resources/language/*/strings.po), following Kodi's GUI language.

The .po files are parsed here instead of via getLocalizedString(): Kodi caches add-on strings
until restart, so updated translations would otherwise stay empty after a deploy.
"""
import os
import re

import xbmc
import xbmcaddon
import xbmcvfs

_ADDON = xbmcaddon.Addon('script.plexux.helper')
_cache = {}


def _load():
    if _cache:
        return _cache
    lang = {'de': 'de_de', 'ar': 'ar_sa'}.get(xbmc.getLanguage(xbmc.ISO_639_1), 'en_gb')
    base = os.path.join(xbmcvfs.translatePath(_ADDON.getAddonInfo('path')), 'resources', 'language')
    for name, use_msgstr in (('en_gb', False), (lang, True)):
        try:
            with open(os.path.join(base, f'resource.language.{name}', 'strings.po'), encoding='utf-8') as f:
                text = f.read()
        except OSError:
            continue
        for sid, msgid, msgstr in re.findall(r'msgctxt "#(\d+)"\s+msgid "(.*)"\s+msgstr "(.*)"', text):
            value = msgstr if use_msgstr and msgstr else msgid
            if value:
                _cache[int(sid)] = value
    return _cache

PLAY, RESUME, RESTART, TRAILER, WATCHED_MARK, UNWATCHED_MARK, RATE, MORE, SHUFFLE = range(32001, 32010)
SEASONS, CAST, GO_SHOW, GO_SEASON, SHUFFLE_SEASON, SEASON_WATCHED, SEASON_UNWATCHED = range(32010, 32017)
SHOW_WATCHED, SHOW_UNWATCHED, KODI_INFO, SEASON_N, SPECIALS, N_SEASONS, ONE_SEASON = range(32017, 32024)
WATCHED, LEFT, DIRECTED, YOUR_RATING, REMOVE_RATING, RATING_LOCAL, EPISODE_N, PLAY_TRAILER = range(32024, 32032)
ACTIVITY_FROM, AND_OTHERS = 32032, 32033
ENDS_AT, MORE_LIKE_THIS, COLLECTION, YOU = 32034, 32035, 32036, 32037
RECOMMENDED, LIBRARY, COLLECTIONS, CATEGORIES, BY, ALL, NOTHING_HERE = range(32040, 32047)
NEXT_EPISODE, PREV_EPISODE, UP_NEXT, NEXT_IN, WATCH_CREDITS, BACK_10, FORWARD_10 = range(32050, 32057)
N_EPISODES, WHICH_VERSION, NO_SUBTITLES = range(32264, 32267)
NEW_EPISODES, SEARCH_HINT, SEARCH_NOTHING, SEARCH_RECENT, MOVIES, SHOWS, EPISODES, PEOPLE = range(32100, 32108)
SPACE, DELETE, CLEAR, KEYBOARD, UPCOMING, MORE_EPISODES, LAST_EPISODE, SKIP_COMMERCIAL = range(32108, 32116)
PLAY_PAUSE, SUBTITLES, AUDIO, PLAYER_SETTINGS, SCRUB_HINT, BUFFERING, PLAY_NOW = range(32057, 32064)
SKIP_CREDITS, OFF, FORCED, MORE_OPTIONS = 32064, 32065, 32066, 32067
SKIP_INTRO, SKIP_INTRO_IN = 32068, 32069
LEFT_IN_SEASON, LEFT_IN_SHOW, LAST_OF_SEASON, PLAYING_NOW = range(32116, 32120)
STOP, INFORMATION, CHAPTERS, STATISTICS, HADES, PPI, DISC_MENU, NORMAL_PLAYER, SUB_NEXT, SUB_LOOK, SUB_SYNC = range(32290, 32301)
MENU_FROM, FROM_AF3, FROM_AF3_HERE, FROM_PLEX, CONNECT_PLEX = range(32301, 32306)
LOOKING, NO_PKC = 32306, 32307
TITLE, TITLES, REMOVE_CONTINUE, NOT_REMOVED = range(32125, 32129)
N_FILMS, SHOW_ALL, WHOLE_COLLECTION = range(32129, 32132)

MONTHS_DE = ['Jan.', 'Feb.', 'März', 'Apr.', 'Mai', 'Juni', 'Juli', 'Aug.', 'Sep.', 'Okt.', 'Nov.', 'Dez.']
MONTHS_AR = ['يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو', 'يوليو', 'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر']
MONTHS_EN = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']


def get(string_id, *args):
    text = _load().get(string_id) or _ADDON.getLocalizedString(string_id)
    try:
        return text % args if args else text
    except TypeError:  # missing/broken translation must never break a page
        return text or ' '.join(str(a) for a in args)


def season_label(number):
    return get(SPECIALS) if number == 0 else get(SEASON_N, number)


def date(iso):
    """Plex-style date in Kodi's GUI language: 'Sep 22, 2008' / '22. Sep. 2008'."""
    try:
        y, m, d = (int(x) for x in iso.split('-'))
    except Exception:
        return ''
    if xbmc.getLanguage(xbmc.ISO_639_1) == 'de':
        return f'{d}. {MONTHS_DE[m - 1]} {y}'
    if xbmc.getLanguage(xbmc.ISO_639_1) == 'ar':
        return f'{d} {MONTHS_AR[m - 1]} {y}'
    return f'{MONTHS_EN[m - 1]} {d}, {y}'


MONTHS_LONG_DE = ['Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli', 'August', 'September', 'Oktober',
                  'November', 'Dezember']
MONTHS_LONG_EN = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
                  'November', 'December']


def month_year(label):
    """Kodi's localised short date (e.g. '06/05/2026') -> 'June 2026' / 'Juni 2026'."""
    import datetime
    import re as _re
    label = (label or '').strip()
    if not label:
        return ''
    month = year = None
    try:
        d = datetime.datetime.strptime(label, xbmc.getRegion('dateshort'))
        month, year = d.month, d.year
    except (ValueError, TypeError):
        m = _re.match(r'(\d{4})-(\d{1,2})', label)
        if m:
            year, month = int(m.group(1)), int(m.group(2))
    if not month:
        m = _re.search(r'(\d{4})', label)
        return m.group(1) if m else ''
    names = {'de': MONTHS_LONG_DE, 'ar': MONTHS_AR}.get(xbmc.getLanguage(xbmc.ISO_639_1), MONTHS_LONG_EN)
    return f'{names[month - 1]} {year}'
