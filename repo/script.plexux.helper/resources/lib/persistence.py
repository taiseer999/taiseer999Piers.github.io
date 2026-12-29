"""Install the small userdata pieces PlexUX needs.

Kodi add-on directories survive a reboot, but keymaps and smart playlists are
loaded from the user profile.  Keeping the canonical copies in this add-on and
repairing managed targets on service start makes the setup reproducible after
a restore, a profile cleanup, or an add-on update.

Files without our marker are treated as user-owned and are never overwritten.
"""
import hashlib
import os
import shutil

import xbmc
import xbmcaddon
import xbmcvfs


MARKER = 'script.plexux.helper'
ASSETS = (
    ('keymap/plexux.xml', 'keymaps/plexux.xml', True),
)


def _path(value):
    return xbmcvfs.translatePath(value)


def _digest(path):
    hasher = hashlib.sha256()
    with open(path, 'rb') as stream:
        for chunk in iter(lambda: stream.read(65536), b''):
            hasher.update(chunk)
    return hasher.digest()


def _is_managed(path):
    if not os.path.exists(path):
        return True
    try:
        with open(path, 'r', encoding='utf-8') as stream:
            return MARKER in stream.read(2048)
    except (OSError, UnicodeError):
        return False


def _replace(source, target):
    os.makedirs(os.path.dirname(target), exist_ok=True)
    temporary = target + '.plexux.tmp'
    shutil.copyfile(source, temporary)
    os.replace(temporary, target)


def follow(active):
    """Our key mapping is there with our skin only: in another one its OK and Back would lead nowhere."""
    if active:
        return ensure_installed()
    removed = []
    for _, relative_target, _ in ASSETS:
        target = os.path.join(_path('special://profile'), *relative_target.split('/'))
        if os.path.exists(target) and _is_managed(target):
            os.remove(target)
            removed.append(relative_target)
    if removed:
        xbmc.executebuiltin('Action(reloadkeymaps)')
    return {'removed': removed}


def ensure_installed():
    """Restore missing/outdated managed assets and return a result summary."""
    addon_root = _path(xbmcaddon.Addon().getAddonInfo('path'))
    profile_root = _path('special://profile')
    changed, current, skipped = [], [], []
    reload_keymaps = False

    for relative_source, relative_target, is_keymap in ASSETS:
        source = os.path.join(addon_root, *relative_source.split('/'))
        target = os.path.join(profile_root, *relative_target.split('/'))
        if not os.path.exists(source):
            raise FileNotFoundError(source)
        if os.path.exists(target) and _digest(source) == _digest(target):
            current.append(relative_target)
            continue
        if not _is_managed(target):
            skipped.append(relative_target)
            continue
        _replace(source, target)
        changed.append(relative_target)
        reload_keymaps = reload_keymaps or is_keymap

    if reload_keymaps:
        xbmc.executebuiltin('Action(reloadkeymaps)')
    return {'changed': changed, 'current': current, 'skipped': skipped}
