"""Minimal Plex Media Server access using PlexKodiConnect's stored server + token."""
import http.client
import json
import re
import socket
import threading
import time
from collections import OrderedDict
import urllib.error
import urllib.parse
import urllib.request

import xbmc

PKC_SETTINGS = 'special://profile/addon_data/plugin.video.plexkodiconnect/settings.xml'
_conf = {}
_metadata_cache = OrderedDict()
_metadata_pending = {}
_metadata_lock = threading.Lock()
_idle = []                  # open connections to the server, see _answer()
METADATA_TTL = 60
METADATA_LIMIT = 128


def _pkc_settings():
    import xbmcvfs
    with xbmcvfs.File(PKC_SETTINGS) as f:
        text = f.read()

    def get(key):
        m = re.search(r'<setting id="%s"[^>]*>([^<]*)<' % re.escape(key), text)
        return m.group(1) if m else ''
    return get


def pkc_setting(name):
    """One of PlexKodiConnect's settings, as text ('' when it has none). Read every time: a change counts at once."""
    return _pkc_settings()(name)


def _config():
    if not _conf:
        get = _pkc_settings()
        if not get('ipaddress'):                # a new installation, nobody has signed in yet: look again next time
            raise urllib.error.URLError('no Plex server yet')
        scheme = 'https' if get('https') == 'true' else 'http'
        _conf.update(base=f"{scheme}://{get('ipaddress')}:{get('port') or 32400}", token=get('accessToken'),
                     account_token=get('plexToken'), username=get('username'))
    return _conf


def audio_pick():
    """PKC's 'Who picks the audio stream on playback start?': '0' Plex (its default), '1' Kodi. Read at every
    start, so a change in PKC's settings counts right away."""
    return pkc_setting('audioStreamPick') or '0'


def plex_id(kodi_file):
    """Plex ratingKey from a PKC add-on path (episodes/movies: plex_id=, shows: path segment)."""
    if not kodi_file:
        return None
    m = re.search(r'plex_id=(\d+)', kodi_file) or re.search(r'plexkodiconnect\.\w+/(\d+)/?', kodi_file)
    return m.group(1) if m else None


def _connect(base, timeout):
    scheme, host, port = re.match(r'(https?)://(.*):(\d+)$', base).groups()
    if scheme == 'http':
        return http.client.HTTPConnection(host, int(port), timeout=timeout)
    import ssl
    connection = http.client.HTTPSConnection(host, int(port), timeout=timeout, context=ssl.create_default_context())
    address = re.match(r'(\d+)-(\d+)-(\d+)-(\d+)\.\w+\.plex\.direct$', host)
    if address:
        # The name says the address. Asking for it took up to five seconds, and some routers don't answer at all for an
        # address at home. The certificate is still checked against the name
        connection._create_connection = lambda where, *args, **kwargs: socket.create_connection(
            ('.'.join(address.groups()), where[1]), *args, **kwargs)
    return connection


def _answer(base, method, path, headers, timeout):
    """The server's answer, over a connection that stays open: a new encrypted one costs 27 ms on the box, an open one 1 ms."""
    while True:
        try:
            known, connection = _idle.pop()
        except IndexError:
            known, connection = base, None
        if known != base:                       # another server since then
            connection.close()
            continue
        used = connection is not None
        try:
            connection = connection or _connect(base, timeout)
            if used:
                connection.sock.settimeout(timeout)
            connection.request(method, path, headers=headers)
            answer = connection.getresponse()
            body = answer.read()
        except (http.client.HTTPException, OSError) as exc:
            if connection:
                connection.close()
            if used and isinstance(exc, (ConnectionError, http.client.BadStatusLine)):
                continue                        # the server closed it while nobody needed it
            raise exc if isinstance(exc, OSError) else urllib.error.URLError(exc) from exc
        if answer.will_close:
            connection.close()
        else:
            _idle.append((base, connection))
        if answer.status >= 300:
            raise urllib.error.HTTPError(path.split('?')[0], answer.status, answer.reason, answer.headers, None)
        return body


def request(path, method='GET', timeout=8, **params):
    conf = _config()
    body = _answer(conf['base'], method, path + ('?' + urllib.parse.urlencode(params) if params else ''), {
        'X-Plex-Token': conf['token'], 'Accept': 'application/json',
        # filter/sort names etc. in Kodi's GUI language
        'X-Plex-Language': xbmc.getLanguage(xbmc.ISO_639_1) or 'en',
        'X-Plex-Client-Identifier': 'script.plexux.helper', 'X-Plex-Product': 'PlexUX Helper'}, timeout)
    return json.loads(body) if body else {}


def image_url(path, width=1920, height=1920):
    """PMS artwork the way PlexKodiConnect stores it (so Kodi's texture cache is shared)."""
    if not path:
        return ''
    conf = _config()
    return (f"{conf['base']}/photo/:/transcode?width={width}&height={height}&minSize=1&upscale=0"
            f"&url={path}&X-Plex-Token={conf['token']}")


def cached_metadata(rating_key):
    """Only memory: safe on the path that opens a page before its first frame."""
    key = str(rating_key)
    with _metadata_lock:
        entry = _metadata_cache.get(key)
        if entry and time.monotonic() - entry[0] < METADATA_TTL:
            return entry[1]
    return {}


def metadata(rating_key):
    """Share recent metadata and simultaneous requests (colours, activity and markers)."""
    key = str(rating_key)
    with _metadata_lock:
        entry = _metadata_cache.get(key)
        if entry and time.monotonic() - entry[0] < METADATA_TTL:
            _metadata_cache.move_to_end(key)
            return entry[1]
        pending = _metadata_pending.get(key)
        owner = pending is None
        if owner:
            pending = _metadata_pending[key] = threading.Event()
    if not owner:
        pending.wait(10)
        return cached_metadata(key)
    try:
        md = request(f'/library/metadata/{key}', includeMarkers=1)['MediaContainer']['Metadata'][0]
        if md:
            with _metadata_lock:
                _metadata_cache[key] = (time.monotonic(), md)
                _metadata_cache.move_to_end(key)
                while len(_metadata_cache) > METADATA_LIMIT:
                    _metadata_cache.popitem(last=False)
        return md
    except Exception as exc:
        xbmc.log(f'[plexux] plex metadata {rating_key} failed: {exc!r}', xbmc.LOGWARNING)
        return {}
    finally:
        with _metadata_lock:
            _metadata_pending.pop(key, None)
            pending.set()


def rate(rating_key, rating):
    """rating 0-10 (Plex uses half-stars); -1 removes the rating."""
    request('/:/rate', method='PUT', key=rating_key, identifier='com.plexapp.plugins.library', rating=rating)
    with _metadata_lock:
        _metadata_cache.pop(str(rating_key), None)


def remove_from_continue(rating_key):
    """Plex's 'Remove from Continue Watching': on all devices, until it is watched again. Progress is kept."""
    request('/actions/removeFromContinueWatching', method='PUT', ratingKey=rating_key)


ACTIVITY_QUERY = ('query($id: ID!) { activityFeed(first: 30, metadataID: $id) { nodes { __typename date '
                  'userV2 { username displayName avatar } } } }')


def activity(guid):
    """Friends' activity for a title from Plex's community API (what Plex shows as 'Activity from ...').

    guid: the PMS guid, e.g. 'plex://show/5d9c086c...'. Returns [{'name', 'avatar'}] newest first,
    one entry per person, the signed-in user first (flag 'me'). Undocumented API: failures return [].
    """
    if not guid or not guid.startswith('plex://'):
        return []
    conf = _config()
    body = json.dumps({'query': ACTIVITY_QUERY, 'variables': {'id': guid.rsplit('/', 1)[-1]}}).encode()
    req = urllib.request.Request('https://community.plex.tv/api', data=body, headers={
        'Content-Type': 'application/json', 'Accept': 'application/json', 'X-Plex-Token': conf['account_token'],
        'X-Plex-Client-Identifier': 'script.plexux.helper', 'X-Plex-Product': 'Plex Web', 'X-Plex-Version': '4.145.1'})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            nodes = json.load(resp)['data']['activityFeed']['nodes']
    except Exception as exc:
        xbmc.log(f'[plexux] activity {guid} failed: {exc!r}', xbmc.LOGWARNING)
        return []
    seen, out = set(), []
    folder = xbmcvfs_path('special://profile/addon_data/script.plexux.helper/avatars/')
    for n in sorted(nodes, key=lambda n: n.get('date') or '', reverse=True):
        u = n.get('userV2') or {}
        if not u.get('username') or u['username'] in seen:
            continue
        seen.add(u['username'])
        out.append({'name': u.get('displayName') or u['username'], 'avatar': cached_avatar(u.get('avatar'), folder),
                    'me': u['username'] == conf['username']})
    # like Plex: the signed-in user first ("Activity from You, ...")
    return sorted(out, key=lambda p: not p['me'])


def xbmcvfs_path(special):
    import os
    import xbmcvfs
    path = xbmcvfs.translatePath(special)
    os.makedirs(path, exist_ok=True)
    return path


def cached_avatar(url, folder):
    """plex.tv avatars redirect to a CDN, which Kodi's texture loader doesn't show: keep a local copy."""
    import hashlib
    import os
    if not url:
        return ''
    path = os.path.join(folder, hashlib.md5(url.encode()).hexdigest() + '.png')
    if not os.path.exists(path):
        try:
            with urllib.request.urlopen(url, timeout=8) as resp, open(path, 'wb') as f:
                f.write(resp.read())
        except Exception as exc:
            xbmc.log(f'[plexux] avatar {url} failed: {exc!r}', xbmc.LOGWARNING)
            return ''
    return path
