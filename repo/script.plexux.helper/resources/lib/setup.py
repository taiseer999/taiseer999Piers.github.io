"""First start of the PlexUX skin: hubs and home rows for the user's Plex libraries.

A new installation gets one hub per library with sensible rows. Someone coming from Arctic Fuse 3 with PlexKodiConnect
keeps names, order and rows; only the slow PlexKodiConnect rows are replaced by PlexUX's own (resources/lib/widgets.py).
Everything lands in the skin's normal menu files, so it stays editable in the skin settings.
"""
import collections
import json
import os
import re
import sqlite3
import time
import urllib.parse

import xbmc
import xbmcvfs

from resources.lib import store
from resources.lib import strings as S
from resources.lib.actions import log

SKIN, OLD_SKIN = 'skin.plexux', 'skin.arctic.fuse.3'
HUBS = 'skinvariables-shortcut-hubs.json'
NODES = 'special://profile/addon_data/script.skinvariables/nodes/'
# the skin's pages, the first ones without a meaning of their own there (1106 calendar, 1108 add-ons, 1107 live TV)
HUB_WINDOWS = ('1101', '1102', '1103', '1104', '1109', '1106', '1108', '1107')
ICONS = 'special://skin/extras/icons/'
THEMES = ('movies', 'shows', 'anime', 'kids', 'docs')      # in the order of a new menu
VERSION = 2                 # of the menu files, see ensure_menu()
CONTINUE, LIBRARY_ROWS = 'plexux_reload_cw', 'plexux_reload_lib'
CONTINUE_WATCHING, RECENT_MOVIES, RECENT_SHOWS, RELEASED, UNWATCHED_ROW = 32120, 32121, 32122, 32123, 32124


def nodes(skin=SKIN):
    return xbmcvfs.translatePath(f'{NODES}{skin}/')


def widget(info, **params):
    """Path of a PlexUX row; its reload value changes when the service sees new content."""
    reload_ = CONTINUE if info == 'continue' else LIBRARY_ROWS
    query = ''.join(f'&{k}={urllib.parse.quote(str(v), safe="")}' for k, v in params.items() if v not in (None, ''))
    return f'plugin://script.plexux.helper/?info={info}{query}&reload=$INFO[Window(Home).Property({reload_})]'


def row(label, path, number):
    return {'label': label, 'path': path, 'target': 'videos', 'icon': ICONS + 'film.png', 'widget_style': 'Poster',
            'guid': f'guid-plexux-{number}'}


# ---------------------------------------------------------------- rows of PlexKodiConnect -> PlexUX
def convert_path(path, section=None):
    """PlexUX's row for a PlexKodiConnect one, or None when there is nothing to replace."""
    m = re.search(r'library://video/Plex-(\d+)/\d+_(recommended|recent|random|all)\.xml', path)
    if m:
        return widget(m.group(2), section=m.group(1))
    if re.search(r'plexux_\w+_unwatched\.xsp', path):
        return widget('unwatched', section=section) if section else None
    m = re.search(r'plugin\.video\.plexkodiconnect/\?mode=browseplex&(?:amp;)?key=([^&]+)', path)
    if not m:
        return None
    key = urllib.parse.unquote(m.group(1))
    key = re.sub(r'([?&])X-Plex-Container-(?:Start|Size)=\d+', r'\1', key)
    key = re.sub(r'&+', '&', key).replace('?&', '?').rstrip('?&')
    m = re.fullmatch(r'/hubs/sections/(\d+)/continueWatching(?:/items)?', key)
    if m:
        return widget('continue', section=m.group(1))
    if re.fullmatch(r'/hubs(?:/home)?/continueWatching(?:/items)?', key):
        return widget('continue')
    m = re.fullmatch(r'/library/sections/(\d+)/newest', key)
    if m:
        return widget('released', section=m.group(1))
    m = re.fullmatch(r'/library/sections/(\d+)/recentlyAdded', key)
    if m:
        return widget('recent', section=m.group(1))
    m = re.fullmatch(r'/hubs/home/recentlyAdded\?type=([12])', key)
    if m:
        return widget('recent', type={'1': 'movie', '2': 'show'}[m.group(1)])
    m = re.fullmatch(r'/library/collections/(\d+)/children', key)
    if m:
        return widget('collection', key=m.group(1))
    if key.startswith('/'):
        return widget('hub', key=key)
    return None


def convert_rows(rows):
    text = json.dumps(rows)
    found = collections.Counter(a or b for a, b in re.findall(r'Plex-(\d+)|sections(?:%2F|/)(\d+)', text))
    section = found.most_common(1)[0][0] if found else None
    changed = 0
    for entry in rows:
        new = convert_path(entry.get('path') or '', section)
        if new:
            entry['path'], changed = new, changed + 1
            entry['label'] = re.sub(r'^PKC ', '', entry.get('label') or '')
            if 'plexkodiconnect' in (entry.get('icon') or ''):
                entry['icon'] = ICONS + 'film.png'
    return changed


# ---------------------------------------------------------------- new installation
def read(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
    os.replace(path + '.tmp', path)


def theme(name, kind):
    """What a library is about, from its name: THEMES"""
    name = name.lower()
    return ('anime' if 'anime' in name else 'docs' if 'doku' in name or 'docu' in name
            else 'kids' if 'kid' in name or 'kinder' in name else 'movies' if kind == 'movie' else 'shows')


def in_order(sections):
    """Movies and shows at the top of a new menu, home videos and the like at its end, otherwise as they are."""
    from resources.lib import plex
    try:
        found = plex.request('/library/sections')['MediaContainer'].get('Directory') or []
        own = {str(s['key']) for s in found if str(s.get('agent')).endswith('.none')}       # Plex knows nothing about them
    except Exception as exc:         # the order is not worth a menu that is missing
        log(f'order of the libraries: {exc!r}', xbmc.LOGWARNING)
        own = set()
    return sorted(sections, key=lambda s: (str(s[0]) in own, THEMES.index(theme(s[1], s[2]))))


def hub_icon(name, kind, used):
    """PlexUX's own symbols: one glance tells movies, shows, anime and documentaries apart."""
    first = theme(name, kind)
    choice = next((i for i in (first, 'movies' if kind == 'movie' else 'shows', 'library') if i not in used), 'library')
    used.add(choice)
    return f'{ICONS}plexux-{choice}.png'


def hub_rows(section, kind):
    names = ((S.get(CONTINUE_WATCHING), 'continue'), (S.get(S.SEARCH_RECENT), 'recent'), (S.get(RELEASED), 'released'),
             (S.get(S.RECOMMENDED), 'recommended'), (S.get(UNWATCHED_ROW), 'unwatched'))
    return [row(label, widget(info, section=section), f'{section}-{info}') for label, info in names]


def home_rows(kinds):
    """Rows over all libraries."""
    home = [row(S.get(CONTINUE_WATCHING), widget('continue'), 'home-continue')]
    if 'show' in kinds:
        home.append(row(S.get(RECENT_SHOWS), widget('recent', type='show'), 'home-shows'))
    if 'movie' in kinds:
        home.append(row(S.get(RECENT_MOVIES), widget('recent', type='movie'), 'home-movies'))
        home.append(row(S.get(RELEASED), widget('released', type='movie'), 'home-released'))
        home.append(row(S.get(S.RECOMMENDED), widget('recommended', type='movie'), 'home-recommended'))
    return home


def hub(window, name, kind, used):
    return {'label': name, 'icon': hub_icon(name, kind, used), 'path': 'noop', 'window': window,
            'slot': window[2:], 'guid': f'guid-plexux-hub{window}'}


def menu():
    """The menu's entries, also the switched off ones."""
    try:
        return read(nodes() + HUBS)
    except (OSError, ValueError):
        return []


def add_page(window, section, name, kind):
    """One more page at the end of the menu, with the rows a new installation gives it."""
    kept = [h for h in menu() if str(h.get('window')) != window]
    used = {m[1] for h in kept if (m := re.search(r'plexux-(\w+)\.png$', h.get('icon') or ''))}
    write(f'{nodes()}skinvariables-shortcut-{window}widgets.json', hub_rows(section, kind))
    write(nodes() + HUBS, kept + [hub(window, name, kind, used)])


def create(folder, sections):
    """Menu files for the synced Plex libraries."""
    from resources.lib import pages
    hubs, used = [], set()
    for window, (section, name, kind) in zip(HUB_WINDOWS, sections):
        hubs.append(hub(window, name, kind, used))
        write(f'{folder}skinvariables-shortcut-{window}widgets.json', hub_rows(section, kind))
    write(folder + HUBS, hubs)
    pages.forget()
    write(f'{folder}skinvariables-shortcut-homewidgets.json', home_rows({kind for _, _, kind in sections}))
    write(f'{folder}skinvariables-shortcut-homesubmenu.json', [])


def own_icons(hubs, kinds):
    """PlexUX's symbols for the hubs that are named like a library."""
    used = set()
    for hub in hubs:
        kind = kinds.get(hub.get('label'))
        if kind and hub.get('disabled') != 'True':
            hub['icon'] = hub_icon(hub['label'], kind, used)


def _kinds():
    with store.connect() as db:
        return {name: kind for _, name, kind in store.sections(db)}


def has_menu():
    return os.path.exists(os.path.join(nodes(), 'plexux.json'))


def sections():
    """The libraries chosen for this device; none before PlexKodiConnect wrote them down."""
    try:
        with store.connect() as db:
            return store.sections(db)
    except sqlite3.Error:            # its database does not exist yet
        return []


def af3_files(source):
    """{name: content} of an Arctic Fuse 3 menu in this folder; the Plex rows in it become PlexUX's own."""
    found = {}
    for name in sorted(os.listdir(source)) if os.path.isdir(source) else []:
        if re.fullmatch(r'skinvariables-shortcut-\w+\.json', name):
            found[name] = read(os.path.join(source, name))
            if name.endswith('widgets.json') and isinstance(found[name], list):
                convert_rows(found[name])
    return found if HUBS in found and any('widgets' in n for n in found) else {}


def bundled():
    return os.path.join(xbmcvfs.translatePath('special://home/addons/script.plexux.helper/'), 'resources', 'af3_widgets')


def take_af3(source, origin):
    """Menu, rows, submenus and power menu of Arctic Fuse 3 as they are."""
    files = af3_files(source)
    if not files:
        return False
    for name, data in files.items():
        write(os.path.join(nodes(), name), data)
    write(os.path.join(nodes(), 'plexux.json'), {'from': origin, 'version': VERSION})
    log(f'menu from {origin}: {len(files)} files')
    return True


def ensure_menu():
    """Create or take over the menu files once. True when something was written."""
    if not has_menu():
        return take_af3(bundled(), 'af3')
    folder, old = nodes(), nodes(OLD_SKIN)
    marker = os.path.join(folder, 'plexux.json')
    state = read(marker) if os.path.exists(marker) else None
    if state:
        if state.get('version', 0) >= VERSION:
            return False
        path = os.path.join(folder, 'skinvariables-shortcut-hubs.json')
        hubs = read(path)
        own_icons(hubs, _kinds())
        write(path, hubs)
        write(marker, {**state, 'version': VERSION})
        return True
    if os.path.isdir(old) and any('widgets' in n for n in os.listdir(old)):
        os.makedirs(folder, exist_ok=True)
        converted = 0
        for name in sorted(os.listdir(old)):
            if not re.fullmatch(r'skinvariables-shortcut-\w+\.json', name) or 'searchwidgets' in name:
                continue
            data = read(os.path.join(old, name))
            if name.endswith('widgets.json') and isinstance(data, list):
                converted += convert_rows(data)
            if name == 'skinvariables-shortcut-hubs.json':
                own_icons(data, _kinds())
            write(os.path.join(folder, name), data)
        log(f'menu taken over from {OLD_SKIN}: {converted} rows converted')
        origin = OLD_SKIN
    else:
        found = sections()
        if not found:
            return False            # PlexKodiConnect has not asked the server yet: install.py looks again
        create(folder, in_order(found))
        log(f'menu created for {len(found)} Plex libraries')
        origin = 'plex'
    write(marker, {'from': origin, 'version': VERSION})
    return True


def recreate():
    """Menu and rows from scratch, from the libraries as they are now."""
    found = sections()
    if not found:
        return False
    create(nodes(), in_order(found))
    write(os.path.join(nodes(), 'plexux.json'), {'from': 'plex', 'version': VERSION})
    return True


def take_over_settings():
    """The old skin's settings, before the new skin runs for the first time (Kodi writes its own file then)."""
    folder = xbmcvfs.translatePath('special://profile/addon_data/')
    source, target = (os.path.join(folder, s, 'settings.xml') for s in (OLD_SKIN, SKIN))
    if os.path.exists(target) or not os.path.exists(source):
        return False
    with open(source, encoding='utf-8') as f:
        text = f.read()
    text = text.replace(OLD_SKIN, SKIN)
    # Plex orange with dark text instead of the old skin's orange; rebuild the generated files
    for name in ('focuscolor.name', 'revertselectedtext', 'infotags.style', 'homeswitcher.loopback',
                 r'script-skinvariables-[\w-]*hash', r'script-skinviewtypes-checksum'):
        text = re.sub(rf'\n\s*<setting id="{name}"[^>]*?(?:/>|>[^<]*</setting>)', '', text, flags=re.I)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, 'w', encoding='utf-8') as f:
        f.write(text)
    return True


def generated_file():
    """The includes Script SkinVariables builds from the menu files (missing after a fresh install or update)."""
    folder = xbmcvfs.translatePath(f'special://home/addons/{SKIN}/1080i/')
    return any(n.startswith('script-skinvariables-generator-includes') for n in os.listdir(folder)) if os.path.isdir(folder) else True


def rebuild():
    """Build the menus again, the way the skin does it: it then knows what they were built from and stays quiet."""
    xbmc.executebuiltin(f'Skin.SetString(Shortcuts.RebuildDateTime,{time.strftime("%Y-%m-%d_%H:%M:%S")})')
    xbmc.executebuiltin('AlarmClock(rebuild_shortcuts,RunScript(script.skinvariables,"run_executebuiltin='
                        'special://skin/shortcuts/skinvariables-build-templates.json",use_rules),00:01,silent)')
