"""RunScript(script.plexux.helper,<command>): entries of the settings page and the skin."""
import sys

import xbmc
import xbmcaddon
import xbmcgui

from resources.lib import actions


ADDON_SETTINGS = 10140          # window id of the settings page


def settings_closed():
    """The settings page is still closing while this runs. A page opened before that never got its focus: in the menu
    editor right did nothing and OK tried to play the hub."""
    for _ in range(60):
        if xbmcgui.getCurrentWindowDialogId() != ADDON_SETTINGS:
            return
        xbmc.sleep(50)


def page(builtin):
    def run():
        settings_closed()
        xbmc.executebuiltin(builtin)
    return run


def rebuild_menu():
    from resources.lib import setup
    from resources.lib import strings as S
    settings_closed()
    choices = [(S.FROM_AF3, lambda: setup.take_af3(setup.bundled(), 'af3'))]
    here = setup.nodes(setup.OLD_SKIN)
    if setup.af3_files(here):
        choices.append((S.FROM_AF3_HERE, lambda: setup.take_af3(here, setup.OLD_SKIN)))
    if setup.sections():
        choices.append((S.FROM_PLEX, setup.recreate))
    picked = xbmcgui.Dialog().select(S.get(S.MENU_FROM), [S.get(c[0]) for c in choices])
    if picked >= 0 and xbmcgui.Dialog().yesno('PlexUX', S.get(32233)) and choices[picked][1]():
        setup.rebuild()


def plex_settings():
    """Server, account and libraries; the first time PlexKConnect is installed for that."""
    from resources.lib import install
    settings_closed()
    if install.has(install.PKC):
        xbmc.executebuiltin('Addon.OpenSettings(plugin.video.plexkodiconnect)')
    else:
        install.connect()


def start():
    """The add-on was opened: its settings, or the rest of the installation."""
    from resources.lib import install
    if xbmc.getSkinDir() != install.SKIN:
        if install.welcome():
            install.skin()
    else:
        xbmcaddon.Addon().openSettings()


def build_menu():
    from resources.lib import setup
    setup.rebuild()


def edit_pages():
    from resources.lib import pages
    from resources.lib import setup
    settings_closed()
    if pages.edit():
        setup.rebuild()


COMMANDS = {
    'select': actions.on_select,                # same as the service's OK handling
    'skin_settings': page('ActivateWindow(skinsettings)'),
    'edit_pages': edit_pages,                   # which library a page belongs to
    'edit_menu': page('ActivateWindow(1115)'),  # the skin's page for hubs and their rows
    'plex_settings': plex_settings,
    'kodi_settings': page('ActivateWindow(settings)'),
    'rebuild_menu': rebuild_menu,
    'build_menu': build_menu,                   # after a change of the menu files, see docs/SETUP.md
}

if __name__ == '__main__':
    args = sys.argv[1:]
    if args[:1] == ['details'] and len(args) == 3:       # details,<dbtype>,<dbid>
        actions.open_details(args[1], int(args[2]))
    else:
        COMMANDS.get(args[0] if args else '', start)()
