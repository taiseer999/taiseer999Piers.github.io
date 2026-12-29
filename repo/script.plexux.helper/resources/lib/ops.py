"""Item operations shared by the detail page and the Plex-style menu."""
import json
import os
import random
import socket
import threading
import time

import xbmc
import xbmcgui
import xbmcvfs

from resources.lib import plex, store
from resources.lib.actions import jsonrpc, log

SET_METHOD = {'episode': 'VideoLibrary.SetEpisodeDetails', 'movie': 'VideoLibrary.SetMovieDetails',
              'tvshow': 'VideoLibrary.SetTVShowDetails'}
AUDIO_LANGUAGE = 'locale.audiolanguage'
DIRECT = '\0plexkodiconnect'       # local socket of our PlexKodiConnect (direct.py there)
AUDIO_HOLD_MAX = 120    # a start that never reaches its picture (or PKC's trailers first) gives the setting back


def plain_url(url):
    """Kodi returns art as 'image://<urlencoded>/', skins show the decoded URL. Kodi's texture manager keys
    textures by that exact string, so use the decoded form: then the fanart the hub already shows is reused
    instantly instead of being loaded again (which showed one black frame)."""
    if url and url.startswith('image://'):
        import urllib.parse
        return urllib.parse.unquote(url[8:].rstrip('/'))
    return url or ''


def local_art(url):
    """Kodi's cached copy of an artwork URL as a local file. Kodi loads remote images through its large texture
    loader, which let them go while PKC resolved the stream (its busy dialog's loop doesn't process our window) and
    loaded them again once the video started: the waiting screen's background vanished for ~0.6 s. A local file
    goes through the normal texture manager and stays loaded as long as it is shown."""
    if not url or url.startswith('/'):
        return url
    try:
        found = jsonrpc('Textures.GetTextures', properties=['cachedurl'],
                        filter={'field': 'url', 'operator': 'is', 'value': url}).get('textures') or []
        path = found and xbmcvfs.translatePath('special://thumbnails/' + found[0]['cachedurl'])
    except Exception as exc:
        log(f'cached artwork lookup failed: {exc!r}', xbmc.LOGWARNING)
        return url
    return path if path and os.path.exists(path) else url


def _stored(query, *args):
    """A query of store.py; None when this Kodi's database looks different (then Kodi is asked)."""
    try:
        with store.connect() as db:
            return query(db, *args)
    except Exception as exc:
        log(f'{query.__name__}{args}: {exc!r}, asking Kodi', xbmc.LOGWARNING)
        return None


def get(kind, dbid, properties):
    """A title with the names of Kodi's JSON-RPC. {} when it does not exist (any more)."""
    found = {'movie': lambda: _stored(store.movie_details, dbid), 'tvshow': lambda: _stored(store.show_details, dbid),
             'season': lambda: _stored(store.season_details, dbid),
             'episode': lambda: _stored(store.episode_details, 'v.idEpisode = ?', (dbid,))}[kind]()
    if found is not None:
        return (found[0] if found else {}) if kind == 'episode' else found
    method = {'episode': 'GetEpisodeDetails', 'movie': 'GetMovieDetails', 'tvshow': 'GetTVShowDetails',
              'season': 'GetSeasonDetails'}[kind]
    res = jsonrpc('VideoLibrary.' + method, **{kind + 'id': dbid, 'properties': properties})
    return res.get(kind + 'details') or {}


def seasons(tvshowid):
    found = _stored(store.season_list, tvshowid)
    if found is None:
        found = jsonrpc('VideoLibrary.GetSeasons', tvshowid=tvshowid,
                        properties=['season', 'episode', 'watchedepisodes', 'art']).get('seasons') or []
    return sorted(found, key=lambda s: s['season'])        # Plex lists Specials first


CANCELLED = 'plexux_cancelled'           # Home property: {"<kind>:<id>": when its start was called off}
CALL_OFF = 'plexux_call_off'             # Home property: Back was pressed in Kodi's own busy window (service.py)
CANCEL_FOR = 90                          # seconds a start can still be on its way (PlexKodiConnect busy with its sync)


def play(kind, dbid, resume, cancelled=None, fade=0):
    """cancelled: an Event set when the user goes back while this start is still being prepared.
    fade: seconds a fade still needs before Kodi may stall; only waited for on Kodi's way, the direct one is that late anyway."""
    log(f'play {kind}={dbid} resume={resume}')
    home = xbmcgui.Window(10000)
    home.clearProperty(CALL_OFF)
    _set_cancelled({k: at for k, at in _cancelled().items() if k != f'{kind}:{dbid}'})
    from resources.lib import versions          # it needs this module, too
    plex_id = plex.plex_id(get(kind, dbid, ['file']).get('file'))
    versions.settle(plex_id)
    hold_audio_language(kind, dbid)
    if (cancelled and cancelled.is_set()) or not (
            _order(plex_id, kind, resume) or not (cancelled and cancelled.wait(fade))
            and jsonrpc('Player.Open', item={kind + 'id': dbid}, options={'resume': resume}) == 'OK'):
        release_audio_language(force=True)
    elif cancelled and cancelled.is_set():       # called off while Kodi took the order
        cancel_start(kind, dbid)


def _order(plex_id, kind, resume):
    """Gives the start straight to our version of PlexKodiConnect (direct.py there). Kodi's way goes over the add-on path: it
    starts a Python only to find out what to play and lets that fail. False: another version or offline, take Kodi's way."""
    if not plex_id:
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(2)
            connection.connect(DIRECT)
            connection.sendall(f'PLAY {plex_id} {kind} {int(resume)}'.encode())
            return connection.recv(16) == b'ok'
    except (OSError, AttributeError):
        return False


def _cancelled():
    now = time.time()
    return {k: at for k, at in json.loads(xbmcgui.Window(10000).getProperty(CANCELLED) or '{}').items() if now - at < CANCEL_FOR}


def _set_cancelled(titles):
    if titles:
        xbmcgui.Window(10000).setProperty(CANCELLED, json.dumps(titles))
    else:
        xbmcgui.Window(10000).clearProperty(CANCELLED)


def cancel_start(kind, dbid):
    """Back or Stop while a video is still starting. PlexKodiConnect works off its orders one after the other and an order
    can't be taken back: remember it, and stop the video the moment it comes up (stop_cancelled)."""
    log(f'start of {kind}={dbid} called off')
    _set_cancelled({**_cancelled(), f'{kind}:{dbid}': time.time()})
    release_audio_language(force=True)
    # Kodi may be opening it at this very moment: keep looking. Later than that Playback.onPlayBackStarted catches it.
    threading.Thread(target=stop_cancelled, args=(15,), daemon=True).start()


def stop_cancelled(wait=0.0):
    """True if what plays now was called off while it was starting; it is stopped. wait: seconds Kodi may take to know what
    it plays (it doesn't yet when it reports the start)."""
    end = time.time() + wait
    while _cancelled():
        players = jsonrpc('Player.GetActivePlayers') or []
        pid = next((p['playerid'] for p in players if p.get('type') == 'video'), None)
        item = (jsonrpc('Player.GetItem', playerid=pid) or {}).get('item') or {} if pid is not None else {}
        name = f"{item.get('type')}:{item.get('id')}"
        if name in _cancelled():
            _set_cancelled({k: at for k, at in _cancelled().items() if k != name})
            log(f'{name} came up after it was called off: stopped')
            jsonrpc('Player.Stop', playerid=pid)
            return True
        if time.time() >= end or xbmc.Monitor().waitForAbort(0.1):
            break
    return False


def _given_back_file(name):
    return os.path.join(plex.xbmcvfs_path('special://profile/addon_data/script.plexux.helper/'), 'given_back_' + name)


def remember_given_back(name, setting, value):
    """A setting held for a start was given back (Settings.SetSettingValue). Kodi writes guisettings.xml only
    when it exits: after a crash or a killed Kodi the held value came back from disk (on 2026-10-21 the refresh
    rate adjustment stayed 'on start' and the menu kept the video's rate). Keep the user's value until Kodi has
    saved it (restore_given_back on the next service start)."""
    try:
        with open(_given_back_file(name), 'w') as stream:
            json.dump({'setting': setting, 'value': value, 'at': time.time()}, stream)
    except OSError as exc:
        log(f'{name}: given-back value not kept: {exc!r}', xbmc.LOGWARNING)


def restore_given_back(name):
    """Service start: put back what a held setting was given back to when Kodi's saved settings are older than
    that (Kodi didn't exit cleanly since). Saved later with another value: the user changed it, leave it."""
    path = _given_back_file(name)
    try:
        with open(path) as stream:
            record = json.load(stream)
        saved = os.path.getmtime(xbmcvfs.translatePath('special://profile/guisettings.xml'))
    except (OSError, ValueError):
        return
    current = jsonrpc('Settings.GetSettingValue', setting=record['setting']).get('value')
    if saved < record['at']:
        if current != record['value']:
            jsonrpc('Settings.SetSettingValue', setting=record['setting'], value=record['value'])
            log(f"{record['setting']} back to {record['value']!r} (Kodi had not saved it: {current!r})")
        return                            # kept until Kodi has written it
    os.remove(path)


def _audio_hold_file():
    return os.path.join(plex.xbmcvfs_path('special://profile/addon_data/script.plexux.helper/'), 'audio_hold')


def _audio_hold():
    try:
        with open(_audio_hold_file()) as stream:
            return json.load(stream)
    except (OSError, ValueError):
        return None


def plex_audio_language(file_path):
    """Kodi's name for the language of the audio track Plex has selected; None with nothing to choose or when
    PKC decides which of several files plays."""
    from resources.lib import versions
    rk = plex.plex_id(file_path)
    media = (plex.metadata(rk) if rk else {}).get('Media') or []
    number = versions.chosen(rk) if len(media) > 1 else 0
    parts = (media[number].get('Part') or []) if number is not None and number < len(media) else []
    if len(parts) != 1:
        return None
    audio = [s for s in parts[0].get('Stream') or [] if s.get('streamType') == 2]
    selected = next((s for s in audio if s.get('selected')), {})
    code = selected.get('languageCode') or selected.get('languageTag')
    if len(audio) < 2 or not code:
        return None
    return xbmc.convertLanguage(code, xbmc.ENGLISH_NAME) or None


def hold_audio_language(kind, dbid):
    """PlexKodiConnect switches to the audio track Plex has selected (English of a German + English file whose
    German track is flagged default) only ~6 s into playback. Kodi switches with a seek that lands on the first
    keyframe: the picture started over with the sound 5 s ahead, then froze until both met again. Kodi opens a
    file with its preferred audio language instead, so name Plex's language for this start; the user's setting
    comes back once the item runs (release_audio_language), after a crash on the next service start."""
    if kind not in ('episode', 'movie') or plex.audio_pick() != '0':
        return
    try:
        language = plex_audio_language(get(kind, dbid, ['file']).get('file'))
        current = jsonrpc('Settings.GetSettingValue', setting=AUDIO_LANGUAGE).get('value')
        hold = _audio_hold()
        if not language or (current == language and not hold):
            return
        with open(_audio_hold_file(), 'w') as stream:   # a hold still running keeps the user's own setting
            json.dump({'setting': hold['setting'] if hold else current, 'item': [kind, dbid], 'at': time.time()},
                      stream)
        if current != language:
            jsonrpc('Settings.SetSettingValue', setting=AUDIO_LANGUAGE, value=language)
        log(f'audio language for the start: {current} -> {language}')
    except Exception as exc:              # never keep a video from starting
        log(f'audio language hold failed: {exc!r}', xbmc.LOGWARNING)


def release_audio_language(item=None, force=False):
    """item: (kind, dbid) of the video that just started. Another one (the old episode, a trailer) keeps the hold
    until AUDIO_HOLD_MAX; force: service start / stop, failed start."""
    hold = _audio_hold()
    if not hold:
        return
    if not force and (item is None or list(item) != hold.get('item')) \
            and time.time() - hold.get('at', 0) < AUDIO_HOLD_MAX:
        return
    jsonrpc('Settings.SetSettingValue', setting=AUDIO_LANGUAGE, value=hold.get('setting') or 'mediadefault')
    remember_given_back('audio', AUDIO_LANGUAGE, hold.get('setting') or 'mediadefault')
    try:
        os.remove(_audio_hold_file())
    except FileNotFoundError:             # two threads can finish the same start
        pass


PROGRESS = ('season', 'episode', 'playcount', 'resume')


def episodes(tvshowid, season=None, properties=PROGRESS):
    """In story order; more than their state only when other properties are asked for."""
    if properties == PROGRESS:
        found = _stored(store.progress, tvshowid)
        if found is not None:
            return [e for e in found if season is None or e['season'] == season]
    else:
        found = _stored(store.episode_details, 'v.idShow = ?' + ('' if season is None else ' AND CAST(v.c12 AS INTEGER) = ?'),
                        (tvshowid,) if season is None else (tvshowid, season))
        if found is not None:
            return found
    params = {'tvshowid': tvshowid, 'properties': list(properties), 'sort': {'method': 'episode', 'order': 'ascending'}}
    if season is not None:
        params['season'] = season
    return jsonrpc('VideoLibrary.GetEpisodes', **params).get('episodes') or []


def next_episode(tvshowid):
    """In-progress episode, else first unwatched (Specials last), else the first one."""
    found = _stored(store.next_episode, tvshowid)
    if found:
        return found
    eps = sorted(episodes(tvshowid), key=lambda e: (e['season'] == 0, e['season'], e['episode']))
    return next((e for e in eps if (e.get('resume') or {}).get('position')), None) or \
        next((e for e in eps if not e.get('playcount') and e['season'] > 0), None) or (eps[0] if eps else None)


def random_episode(tvshowid, season=None):
    eps = [e for e in episodes(tvshowid, season) if season is not None or e['season'] > 0]
    return random.choice(eps)['episodeid'] if eps else None


def set_watched(kind, dbid, watched):
    params = {kind + 'id': dbid, 'playcount': 1 if watched else 0}
    if watched:
        params['resume'] = {'position': 0, 'total': 0}
    jsonrpc(SET_METHOD[kind], **params)   # PlexKodiConnect scrobbles playcount changes to Plex


def set_show_watched(tvshowid, watched, season=None):
    for ep in episodes(tvshowid, season):
        if bool(ep.get('playcount')) != watched:
            set_watched('episode', ep['episodeid'], watched)


def rate(kind, dbid, file_path, title='', current=0, colors=None):
    """Star dialog, then store in Kodi (userrating) and Plex (/:/rate). Returns True if changed."""
    from resources.lib import menu
    from resources.lib import strings as S
    rk = plex.plex_id(file_path)
    rating = menu.rate(title, current or 0, colors=colors, rating_key=rk, art=get(kind, dbid, ['art']).get('art'))
    if rating is None or rating == (current or 0):
        return False
    jsonrpc(SET_METHOD[kind], **{kind + 'id': dbid, 'userrating': rating})
    if rk:
        try:
            plex.rate(rk, rating if rating else -1)
        except Exception as exc:
            log(f'plex rate failed: {exc!r}', xbmc.LOGWARNING)
            xbmcgui.Dialog().notification('Plex', S.get(S.RATING_LOCAL), xbmcgui.NOTIFICATION_WARNING)
    return True


def remove_from_continue(rating_key):
    from resources.lib import strings as S
    from resources.lib import widgets
    try:
        plex.remove_from_continue(rating_key)
    except Exception as exc:
        log(f'remove {rating_key} from Continue Watching failed: {exc!r}', xbmc.LOGWARNING)
        return xbmcgui.Dialog().notification('Plex', S.get(S.NOT_REMOVED), xbmcgui.NOTIFICATION_WARNING)
    widgets.drop_from_continue(rating_key)
    xbmc.executebuiltin('NotifyAll(plexux,continue_changed)')


def kodi_info(kind, dbid):
    li = xbmcgui.ListItem(offscreen=True)
    tag = li.getVideoInfoTag()
    tag.setDbId(dbid)
    tag.setMediaType(kind)
    xbmcgui.Dialog().info(li)
