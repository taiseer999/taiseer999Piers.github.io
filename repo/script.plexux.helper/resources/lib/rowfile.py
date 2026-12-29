"""Ready-made home rows on disk.

Kodi starts a new Python for every row it shows. Everything that would only be loaded for that (database, Plex, texts)
costs more than the row itself, so the service writes each row down and the plugin (plugin.py) just hands it over: this
module is all it needs. A row file is a marshal dump of [query, [entry, ...]], see entry() in widgets.py for the fields.
"""
import marshal

import xbmcgui
import xbmcvfs

FOLDER = 'special://profile/addon_data/script.plexux.helper/rows/'
FORMAT = 1


def clean(query):
    """The query without the value that only makes Kodi load the row again."""
    return query.lstrip('?').split('&reload=')[0].replace('&amp;', '&')


def path(query):
    # a readable, stable name: Python's hash() differs from run to run and hashlib would have to be loaded
    value = 5381
    for char in query:
        value = (value * 33 + ord(char)) & 0xFFFFFFFFFFFF
    return xbmcvfs.translatePath(FOLDER) + f'{value:012x}.row'


def read(query):
    """The entries of a row, or None when it has not been written yet (or by another Python version)."""
    try:
        with open(path(query), 'rb') as f:
            data = marshal.load(f)
        return data[2] if data[0] == FORMAT and data[1] == query else None
    except (OSError, ValueError, EOFError, TypeError, IndexError):
        return None


def list_item(entry):
    """(path, ListItem, is folder)"""
    target, folder, label, art, properties, info, resume = entry
    li = xbmcgui.ListItem(label, offscreen=True)
    li.setArt(art)
    li.setProperties(properties)
    tag = li.getVideoInfoTag()
    for name, value in info:
        getattr(tag, name)(value)
    if resume:
        tag.setResumePoint(*resume)
    return target, li, folder
