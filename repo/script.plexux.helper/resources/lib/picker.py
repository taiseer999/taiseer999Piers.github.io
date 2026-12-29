"""PlexUX's rows in the skin's menu editor ("Add item"): one folder per Plex library, its rows and collections inside."""
import xbmc
import xbmcgui
import xbmcplugin

from resources.lib import sets, setup, store
from resources.lib import strings as S

BASE = 'plugin://script.plexux.helper/?info=menu'
RANDOM = 590                    # Kodi's own text


def entries(params):
    """[(label, path, icon)]"""
    section = params.get('section')
    film = setup.ICONS + 'film.png'
    if section and params.get('collections'):
        return [(c['title'], setup.widget('collection', key=c['rk']), film) for c in sets.of_section(section)]
    with store.connect() as db:
        sections = store.sections(db)
    if section:
        kind = next((k for s, _, k in sections if str(s) == section), 'movie')
        rows = [(r['label'], r['path'], film) for r in setup.hub_rows(section, kind)]
        rows.append((S.get(S.ALL), setup.widget('all', section=section), film))
        rows.append((xbmc.getLocalizedString(RANDOM), setup.widget('random', section=section), film))
        return rows + [(S.get(S.COLLECTIONS), f'{BASE}&section={section}&collections=1', setup.ICONS + 'folder.png')]
    used = set()
    libraries = [(name, f'{BASE}&section={s}', setup.hub_icon(name, kind, used)) for s, name, kind in sections]
    return libraries + [(r['label'], r['path'], film) for r in setup.home_rows({k for _, _, k in sections})]


def show(handle, params):
    items = []
    for label, path, icon in entries(params):
        li = xbmcgui.ListItem(label, offscreen=True)
        li.setArt({'icon': icon, 'thumb': icon})
        items.append((path, li, True))
    xbmcplugin.addDirectoryItems(handle, items, len(items))
    xbmcplugin.endOfDirectory(handle, cacheToDisc=False)
