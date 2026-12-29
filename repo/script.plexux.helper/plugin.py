"""Directory source for the home rows (see resources/lib/widgets.py).

plugin://script.plexux.helper/?info=<row>&section=<Plex library id>&type=movie|show&limit=<n>

Kodi starts a new Python for every row: only what a ready-made row needs is loaded here.
"""
import sys

import xbmc
import xbmcplugin

from resources.lib import rowfile


def build(query):
    """First time: build the row now and write it down for the next time."""
    from resources.lib import widgets
    try:
        return widgets.write_row(query)[0]
    except Exception as exc:
        xbmc.log(f'[plexux] row {query}: {exc!r}', xbmc.LOGERROR)
        return []


def main():
    handle, query = int(sys.argv[1]), rowfile.clean(sys.argv[2])
    if query.startswith('info=menu'):                             # the skin's menu editor looks for rows to add
        from urllib.parse import parse_qsl
        from resources.lib import picker
        return picker.show(handle, dict(parse_qsl(query)))
    entries = rowfile.read(query)
    if entries is None:
        entries = build(query)
    xbmcplugin.setContent(handle, 'videos')
    xbmcplugin.addDirectoryItems(handle, [rowfile.list_item(e) for e in entries], len(entries))
    xbmcplugin.endOfDirectory(handle, cacheToDisc=False)
    xbmc.executebuiltin('SetProperty(plexux_ready,1,Home)')      # the start picture waits for the first row


if __name__ == '__main__':
    main()
