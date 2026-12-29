"""A new installation in as few steps as possible: this add-on brings the rest.

    this add-on is installed -> it asks once -> skin -> PlexKodiConnect, which asks for the Plex account and the libraries
    -> it says that reading them takes a while -> the menu is made from them, the rows fill up meanwhile

One yes is enough: it names everything that comes. Kodi would ask again for the skin, for keeping the skin (and go back
after ten seconds without an answer) and for PlexKodiConnect; agreed() answers those questions, and only those.

Kodi takes an add-on that its own repository has from there, even when it is older than what is needed ("Update official
add-ons from": official repositories only). script.skinvariables is such a case and the skin could not be installed.
Any repository is therefore allowed while the skin is being installed, and only then.
"""
import contextlib
import json
import os
import shutil
import threading
import time

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

from resources.lib import actions
from resources.lib import persistence
from resources.lib import setup
from resources.lib import strings as S

SKIN, PKC, REPOSITORY = setup.SKIN, 'plugin.video.plexkodiconnect', 'repository.plexux'
UPDATES, ANY = 'addons.updatemode', 1
ASKED = 'setup_asked'
CHECK = 3.0             # seconds between two looks
LISTED = 60.0           # so long a repository that was just added may take to tell what it has
BUILD = 90.0            # so long the skin may take for its first menus, afterwards it goes on without them
RELOAD = 45.0           # so long it takes until the skin has loaded itself with the new menu
FILL = 60.0             # the rows follow the first sync this often
WELCOME, FAILED, LIBRARY, READING = 32270, 32271, 32272, 32279
DOWNLOAD, KEEP = 24101, 13111       # Kodi's texts: "Would you like to download this add-on?", "... to keep this change?"
YES = 11                            # the button in Kodi's yes/no window, in every skin


def rpc(method, **params):
    answer = json.loads(xbmc.executeJSONRPC(json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params})))
    return answer.get('result')


def has(addon):
    return bool(xbmc.getCondVisibility(f'System.HasAddon({addon})'))


def built():
    """The skin has made its menus. The first time it does that by itself on Home, and then loads itself again: a window that
    PlexKodiConnect has open at that moment is gone for good, and PlexKodiConnect waits for its answer for ever."""
    return bool(xbmcvfs.exists('special://skin/1080i/script-skinvariables-generator-includes-.xml'))


def asks():
    """A question is open: ours has to wait."""
    return bool(xbmc.getCondVisibility('System.HasActiveModalDialog | Window.IsVisible(progressdialog)'))


def busy():
    """Something is being installed, too. PlexKodiConnect shows its first sync the same way, for many minutes."""
    return asks() or bool(xbmc.getCondVisibility('Window.IsVisible(extendedprogressdialog)'))


@contextlib.contextmanager
def agreed(question, wait=0.0):
    """Press Yes in Kodi's own question with this text while the block runs, and up to `wait` seconds longer until it came."""
    over, pressed = threading.Event(), threading.Event()
    text = xbmc.getLocalizedString(question)

    def press():
        while not over.wait(0.1):
            if (text and xbmc.getCondVisibility('Window.IsActive(yesnodialog)')
                    and text in xbmc.getInfoLabel('Control.GetLabel(9)')):
                xbmc.executebuiltin(f'SendClick(10100,{YES})')
                pressed.set()
                return
    worker = threading.Thread(target=press, daemon=True)
    worker.start()
    try:
        yield
        pressed.wait(wait)
    finally:
        over.set()
        worker.join()


def installed(addon, patience=6.0):
    """Wait for Kodi's installation: until the add-on is there and its windows are gone. False when neither the add-on nor a
    window has shown up for a while (cancelled, no connection)."""
    monitor, last = xbmc.Monitor(), time.monotonic()
    while time.monotonic() - last < patience:
        if busy():
            last = time.monotonic()
        elif has(addon):
            return True
        if monitor.waitForAbort(0.25):
            break
    return has(addon)


def fetch(addon):
    """Kodi's own installation with its progress window. True when it is there afterwards."""
    before = (rpc('Settings.GetSettingValue', setting=UPDATES) or {}).get('value')
    if before is not None and before != ANY:
        rpc('Settings.SetSettingValue', setting=UPDATES, value=ANY)
    try:
        # not executebuiltin(..., True): that stops every thread of this add-on until Kodi is done, the one that answers too
        with agreed(DOWNLOAD):
            xbmc.executebuiltin(f'InstallAddon({addon})')
            there = installed(addon)
    finally:
        if before is not None and before != ANY:
            rpc('Settings.SetSettingValue', setting=UPDATES, value=before)
    return there


def repository():
    """PlexKConnect comes from PlexUX's own repository only. Somebody who installed this build from zip files does not have it:
    it lies in this add-on and is put where Kodi keeps its add-ons. True when Kodi knows it."""
    if has(REPOSITORY):
        return True
    source = os.path.join(xbmcvfs.translatePath(xbmcaddon.Addon('script.plexux.helper').getAddonInfo('path')), 'resources', 'repository', REPOSITORY)
    target = os.path.join(xbmcvfs.translatePath('special://home/addons/'), REPOSITORY)
    try:
        shutil.copytree(source, target, dirs_exist_ok=True)
    except OSError as error:
        actions.log(f'repository: {error!r}')
        return False
    xbmc.executebuiltin('UpdateLocalAddons')
    monitor = xbmc.Monitor()
    for _ in range(40):         # Kodi finds it, but switched off
        rpc('Addons.SetAddonEnabled', addonid=REPOSITORY, enabled=True)
        if has(REPOSITORY) or monitor.waitForAbort(0.5):
            break
    return has(REPOSITORY)


def listed(addon, kind='xbmc.addon.video'):
    """Wait until a repository offers this add-on: InstallAddon does nothing at all for one that Kodi has not heard of."""
    monitor, end, asked = xbmc.Monitor(), time.monotonic() + LISTED, False
    while True:
        found = (rpc('Addons.GetAddons', installed=False, type=kind) or {}).get('addons') or []
        if any(a.get('addonid') == addon for a in found):
            return True
        if not asked:
            asked = True
            xbmc.executebuiltin('UpdateAddonRepos')
        if time.monotonic() > end or monitor.waitForAbort(1.0):
            return False


def fetch_pkc():
    progress = xbmcgui.DialogProgressBG()
    progress.create('PlexUX', S.get(S.LOOKING))
    try:
        found = repository() and listed(PKC)
    finally:
        progress.close()
    actions.log(f'installation: PlexKConnect {"found" if found else "not offered by any repository"}')
    return found and fetch(PKC)


def skin():
    """Install the skin if it is missing and switch to it."""
    if not has(SKIN) and not fetch(SKIN):
        xbmcgui.Dialog().ok('PlexUX', S.get(FAILED))
        return False
    if xbmc.getSkinDir() != SKIN:
        # not on Home: the skin builds its menu there the first time and loads itself again, underneath Kodi's question
        xbmc.executebuiltin('ActivateWindow(settings)')
        with agreed(KEEP, 20.0):
            rpc('Settings.SetSettingValue', setting='lookandfeel.skin', value=SKIN)
        for _ in range(50):
            if not xbmc.getCondVisibility('Window.IsActive(yesnodialog)'):
                break
            xbmc.sleep(100)
        xbmc.executebuiltin('ActivateWindow(home)')
    return True


def welcome():
    """The one question. Kodi's own library stays as it is: only connect() brings PlexKConnect."""
    text, default = S.get(WELCOME), xbmcgui.DLG_YESNO_YES_BTN
    return xbmcgui.Dialog().yesno('PlexUX', text, defaultbutton=default)


def connect():
    """PlexKConnect on demand. Somebody who has videos in Kodi's own library loses that list, so No is the default there."""
    if has(PKC):
        return True
    text, default = S.get(S.CONNECT_PLEX), xbmcgui.DLG_YESNO_YES_BTN
    if xbmc.getCondVisibility('Library.HasContent(movies) | Library.HasContent(tvshows) | Library.HasContent(musicvideos)'):
        text, default = f'{text}[CR]{S.get(LIBRARY)}', xbmcgui.DLG_YESNO_NO_BTN
    if not xbmcgui.Dialog().yesno('PlexUX', text, defaultbutton=default):
        return False
    if not fetch_pkc():
        xbmcgui.Dialog().ok('PlexUX', S.get(S.NO_PKC))
    return has(PKC)


def first_sync():
    """PlexKodiConnect has not read everything yet: minutes, or an hour with tens of thousands of titles."""
    return xbmcaddon.Addon(PKC).getSetting('SyncInstallRunDone') != 'true'


class Installation:
    """Looks every few seconds what is still missing; costs nothing more once everything is there."""

    def __init__(self, fill=lambda: None):
        self.fill, self.fill_next = fill, 0.0       # fill(): the rows show what has been read so far
        self.reading = None         # the first sync is running; None: not known yet
        self.told, self.reload_end = False, 0.0
        self.next = 0.0
        self.keys = None            # the skin the key mapping was last set for
        self.settled = False
        self.sections = None
        self.quiet, self.waited = 0, 0.0
        self.worker = None

    def tick(self):
        if time.monotonic() < self.next:
            return
        self.next = time.monotonic() + CHECK
        active = xbmc.getSkinDir() == SKIN
        if active != self.keys:
            self.keys = active
            actions.log(f'keys: {persistence.follow(active)}')
        if self.reading is not False and time.monotonic() >= self.fill_next and has(PKC):
            self.follow_sync()
        if time.monotonic() < self.reload_end and not busy():
            # the skin has loaded itself again and closed the progress of the sync with that: nobody would know of it
            xbmc.executebuiltin('ActivateWindow(extendedprogressdialog)')
        if self.settled or self.worker and self.worker.is_alive():
            return
        self.quiet = 0 if (asks if active and has(PKC) else busy)() else self.quiet + 1
        if active and not built() and self.waited < BUILD:
            self.waited, self.quiet = self.waited + CHECK, 0
        if self.quiet < 2:
            return
        if not active:
            self.offer()
        elif not has(PKC):
            self.settled = setup.has_menu()         # Plex is optional here: connect() from the settings
        else:
            self.menu()

    def offer(self):
        # with the skin already there somebody chose another one
        if has(REPOSITORY) and not has(SKIN):
            self.once(SKIN, lambda: welcome() and skin())

    def once(self, what, func):
        """Ask one time only. Opening the add-on asks again."""
        addon = xbmcaddon.Addon('script.plexux.helper')
        asked = addon.getSetting(ASKED).split()
        if what in asked:
            return
        addon.setSetting(ASKED, ' '.join(asked + [what]))
        actions.log(f'installation: {what}')
        self.worker = threading.Thread(target=func, daemon=True)
        self.worker.start()

    def menu(self):
        """The menu comes from the libraries PlexKodiConnect writes down before it reads what is in them. That takes
        minutes for a large library, the rows fill up meanwhile."""
        if setup.has_menu():
            self.settled = True
            return
        sections = setup.sections()
        if sections and sections == self.sections:
            if not self.told:       # before the menu: the skin loads itself again then, and must not do that under a window
                self.told = True
                self.worker = threading.Thread(target=lambda: xbmcgui.Dialog().ok('PlexUX', S.get(READING)), daemon=True)
                self.worker.start()
            elif setup.ensure_menu():
                self.fill()         # all rows are ready when the pages come, also the empty ones
                setup.rebuild()
                self.reload_end = time.monotonic() + RELOAD
                from resources.lib import library
                library.publish_tabs()
                self.settled = True
        self.sections = sections

    def follow_sync(self):
        """PlexKodiConnect tells Kodi about new titles only at the end of a sync."""
        self.fill_next = time.monotonic() + FILL
        before, self.reading = self.reading, first_sync()
        if before or self.reading:
            self.fill()
