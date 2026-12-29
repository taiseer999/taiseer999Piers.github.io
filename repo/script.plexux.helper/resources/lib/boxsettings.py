"""Self-healing box settings PlexUX relies on (checked at every service start).

Kodi and skin settings are only (re)applied while they are at Kodi's/the skin's default, e.g. after a settings
reset or migration; a value the user chose deliberately is left alone.
"""
import json
import os
import re
import urllib.parse

import xbmc
import xbmcvfs

from resources.lib import options

# setting -> (Kodi default, PlexUX value)
KODI_SETTINGS = {
    # switch to the video's refresh rate at start and back at stop (the closing screen covers the switch)
    'videoplayer.adjustrefreshrate': (0, 2),
    # pause 1.5 s after a refresh rate switch until the TV shows a picture again
    'videoscreen.delayrefreshchange': (0, 15),
    # screensaver after 5 min, also for a paused video (not just dimming)
    'screensaver.time': (3, 5),
    'screensaver.usedimonpause': (True, False),
    # 4K modes only: the TV never falls back to 1080p for a video
    'videoscreen.whitelist': ([], ['0384002160060.00000pstd', '0384002160059.94006pstd', '0384002160050.00000pstd',
                                   '0384002160030.00000pstd', '0384002160029.97003pstd', '0384002160025.00000pstd',
                                   '0384002160024.00000pstd', '0384002160023.97602pstd']),
}
SCREENSAVER = ('screensaver.xbmc.builtin.dim', 'screensaver.arctic.mirage')
SKIN = 'skin.plexux'
SKIN_STRINGS = {'OSD_Timeout': '5'}           # playback controls close after 5 s without input
KODI_CONF = '/storage/.config/kodi.conf'    # CoreELEC appends it to Kodi's environment at start
KODI_ENV = {'MALLOC_ARENA_MAX': '2'}        # 69 Kodi threads each kept up to 64 MB of freed heap

# PKC widgets: Plex returns whole libraries for hub keys like /hubs/home/recentlyAdded?type=1 (thousands of movies,
# 200 s of CPU per widget refresh). Plex's own apps always ask for a page; so do our widgets. PKC fetches Kodi's
# details for every item (measured ~60 ms each): 10 items 0.6 s, 25 1.5 s, 50 2.9 s, 100 5.9 s, 200 11.8 s.
WIDGET_LIMIT = 25
PAGE = 'X-Plex-Container-Start%3D0%26X-Plex-Container-Size%3D'
# PKC compares these keys exactly (they set the mixed movie/episode content type) - and they are small anyway
WIDGET_EXACT_KEYS = {'/hubs/home/continueWatching', '/hubs/continueWatching', '/hubs/home/recentlyAdded?type=2',
                     'watchlist'}
WIDGET_KEY = re.compile(r'(plugin://plugin\.video\.plexkodiconnect/\?mode=browseplex&(?:amp;)?key=)([^&"<,)\s]+)')
SKINVARIABLES = 'special://profile/addon_data/script.skinvariables/nodes/' + SKIN + '/'


def jsonrpc(method, **params):
    req = {'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params}
    return json.loads(xbmc.executeJSONRPC(json.dumps(req)))


def ensure_kodi_settings(changed):
    for setting, (default, value) in KODI_SETTINGS.items():
        current = jsonrpc('Settings.GetSettingValue', setting=setting).get('result', {}).get('value')
        if current == default and current != value:
            jsonrpc('Settings.SetSettingValue', setting=setting, value=value)
            changed.append(setting)
    default, value = SCREENSAVER
    addon = jsonrpc('Addons.GetAddonDetails', addonid=value, properties=['enabled']).get('result', {}).get('addon')
    current = jsonrpc('Settings.GetSettingValue', setting='screensaver.mode').get('result', {}).get('value')
    if addon and addon.get('enabled') and current == default:
        jsonrpc('Settings.SetSettingValue', setting='screensaver.mode', value=value)
        changed.append('screensaver.mode')


def ensure_skin_strings(changed):
    if xbmc.getSkinDir() != SKIN:
        return
    for name, value in SKIN_STRINGS.items():
        if not xbmc.getInfoLabel(f'Skin.String({name})'):
            xbmc.executebuiltin(f'Skin.SetString({name},{value})')
            changed.append('skin:' + name)


def ensure_kodi_env(changed):
    if not os.path.isdir(os.path.dirname(KODI_CONF)):
        return                                     # not CoreELEC/LibreELEC
    try:
        with open(KODI_CONF, encoding='utf-8') as f:
            text = f.read()
    except OSError:
        text = ''
    missing = [f'{k}={v}' for k, v in KODI_ENV.items() if not re.search(rf'^\s*{k}=', text, re.M)]
    if missing:
        header = '' if text else '# PlexUX: limit glibc malloc arenas (active after the next Kodi start)\n'
        with open(KODI_CONF, 'a', encoding='utf-8') as f:
            f.write(header + ('' if not text or text.endswith('\n') else '\n') + '\n'.join(missing) + '\n')
        changed.append('kodi.conf')


def limit_widget_keys(text):
    """Append a page size to every PKC browseplex widget key that has none. Returns (text, count)."""
    count = 0

    def add(m):
        nonlocal count
        key = m.group(2)
        own = re.search(re.escape(PAGE) + r'(\d+)$', key)
        if own:                                   # our page from an earlier version: follow WIDGET_LIMIT
            if own.group(1) == str(WIDGET_LIMIT):
                return m.group(0)
            count += 1
            return m.group(1) + key[:own.start(1)] + str(WIDGET_LIMIT)
        if 'X-Plex-Container-Size' in key or urllib.parse.unquote(key) in WIDGET_EXACT_KEYS:
            return m.group(0)
        count += 1
        sep = '%26' if '%3f' in key.lower() else '%3F'
        return f'{m.group(1)}{key}{sep}{PAGE}{WIDGET_LIMIT}'
    return WIDGET_KEY.sub(add, text), count


def ensure_widget_limits(changed):
    """Widget definitions (survive skin updates) and the skin's generated includes (rebuilt from them)."""
    folders = [xbmcvfs.translatePath(SKINVARIABLES),
               xbmcvfs.translatePath(f'special://home/addons/{SKIN}/1080i/')]
    reload_skin = False
    for folder in folders:
        if not os.path.isdir(folder):
            continue
        for name in os.listdir(folder):
            if not (name.startswith('skinvariables-shortcut-') and name.endswith('.json')
                    or name.startswith('script-skinvariables-generator-includes') and name.endswith('.xml')):
                continue
            path = os.path.join(folder, name)
            with open(path, encoding='utf-8', newline='') as f:
                text = f.read()
            text, count = limit_widget_keys(text)
            if count:
                tmp = path + '.plexux.tmp'
                with open(tmp, 'w', encoding='utf-8', newline='') as f:
                    f.write(text)
                os.replace(tmp, path)
                changed.append(f'widgets:{name}({count})')
                reload_skin = reload_skin or name.endswith('.xml')
    return reload_skin


def ensure():
    changed = []
    if options.flag('tune_kodi', False):        # settings page: "Recommended Kodi settings for 4K TV boxes"
        ensure_kodi_settings(changed)
        ensure_kodi_env(changed)
    ensure_skin_strings(changed)
    reload_skin = ensure_widget_limits(changed)
    return {'changed': changed, 'reload_skin': reload_skin}
