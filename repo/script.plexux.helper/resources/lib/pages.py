"""Which page of the menu belongs to which Plex library: that library gets the tabs Library, Collections, Categories there.

Without a choice it is the library most rows of the page come from. A page with rows from several ones (movies and anime,
like Home) can be told to have none: it then has no tabs. The rows themselves are edited in the skin's menu editor.
"""
import os

import xbmc
import xbmcgui

from resources.lib import setup
from resources.lib import strings as S

FILE = 'plexux-pages.json'          # next to the menu files: {"1101": "8", "1102": ""}; no entry = decided by the rows
AUTO, MIXED, ADD, WHICH, NOTHING, HEADING = range(32273, 32279)


def chosen():
    try:
        return setup.read(os.path.join(setup.nodes(), FILE))
    except (OSError, ValueError):
        return {}


def choose(window, section):
    """section: a library, '' for none, None to go by the rows."""
    choices = chosen()
    choices.pop(str(window), None)
    if section is not None:
        choices[str(window)] = str(section)
    setup.write(os.path.join(setup.nodes(), FILE), choices)


def forget():
    path = os.path.join(setup.nodes(), FILE)
    if os.path.exists(path):
        os.remove(path)


def hubs():
    """[(window, name)] of the pages that are in the menu."""
    return [(str(h['window']), xbmc.getInfoLabel(h['label']) if h['label'].startswith('$') else h['label'])
            for h in setup.menu() if h.get('disabled') != 'True' and str(h.get('window')) in setup.HUB_WINDOWS]


def _pick_library(window, name, names, by_rows):
    libraries = list(names)
    current = chosen().get(window)
    options = [None, ''] + libraries
    lines = [S.get(AUTO) % names.get(by_rows, S.get(NOTHING)), S.get(MIXED)] + [names[k] for k in libraries]
    picked = xbmcgui.Dialog().select(S.get(WHICH) % name, lines, preselect=options.index(current) if current in options else 0)
    if picked >= 0:
        choose(window, options[picked])


def edit():
    """The list of pages, from the settings of PlexUX. True when a page was added: the menu has to be built again."""
    from resources.lib import library
    added, at = False, -1
    libraries = {key: (name, kind) for key, name, kind in ((str(k), n, t) for k, n, t in setup.sections())}
    names = {key: name for key, (name, _) in libraries.items()}
    while True:
        pages, rows, now = hubs(), library.rows_sections(), library.hub_sections()
        choices = chosen()
        lines = []
        for window, name in pages:
            by_rows = names.get(rows.get(int(window)), S.get(NOTHING))
            lines.append(xbmcgui.ListItem(name, S.get(AUTO) % by_rows if window not in choices
                                          else names.get(choices[window]) or S.get(MIXED)))
        free = [w for w in setup.HUB_WINDOWS if w not in {p[0] for p in pages}]
        missing = [k for k in libraries if k not in now.values()] if free else []
        lines += [xbmcgui.ListItem(S.get(ADD) % names[k]) for k in missing]
        at = xbmcgui.Dialog().select(S.get(HEADING), lines, preselect=at, useDetails=True)
        if at < 0:
            break
        if at < len(pages):
            window, name = pages[at]
            _pick_library(window, name, names, rows.get(int(window)))
        else:
            key = missing[at - len(pages)]
            setup.add_page(free[0], key, *libraries[key])
            choose(free[0], None)
            added = True
    library.publish_tabs()
    return added
