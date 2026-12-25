# -*- coding: utf-8 -*-
"""Kodi skin helper: expose up to 20 playlists as Window(10000) properties."""

import os
import re

import xbmc
import xbmcgui
import xbmcvfs

MAX_SLOTS = 20
PLAYLIST_VFS = "special://profile/playlists/video/"
EXTENSIONS = (".xsp", ".m3u", ".m3u8", ".strm")


def _get_xsp_name(filepath):
    """Return the <name> tag value from an .xsp XML file, or None."""
    try:
        with open(filepath, "r", encoding="utf-8", errors="ignore") as fh:
            raw = fh.read()
    except Exception:
        return None

    # Match <name>...</name> (first occurrence, case-insensitive)
    m = re.search(r"<name[^>]*>([^<]+)</name>", raw, re.IGNORECASE)
    return m.group(1).strip() if m else None


def _display_name(fname):
    """Return display name: xsp <name> tag or filename minus extension."""
    if fname.lower().endswith(EXTENSIONS):
        ext = next(ext for ext in EXTENSIONS if fname.lower().endswith(ext))
        return fname[: -len(ext)]
    return fname


def update_playlist_properties():
    """Populate Window(10000) with playlist label/path properties."""
    win = xbmcgui.Window(10000)

    # Resolve Kodi virtual path to real filesystem path
    real_path = xbmcvfs.translatePath(PLAYLIST_VFS)

    if not os.path.isdir(real_path):
        return

    raw_files = os.listdir(real_path)

    # Filter and sort case-insensitively
    files = sorted(
        (f for f in raw_files if f.lower().endswith(EXTENSIONS)),
        key=lambda x: x.lower(),
    )

    for i, fname in enumerate(files[:MAX_SLOTS], start=1):
        full_path = os.path.join(real_path, fname)
        vfs_path = f"{PLAYLIST_VFS}{fname}"

        if fname.lower().endswith(".xsp"):
            display = _get_xsp_name(full_path) or _display_name(fname)
        else:
            display = _display_name(fname)

        win.setProperty(f"masterwork.pl.{i}.label", display)
        win.setProperty(f"masterwork.pl.{i}.path", vfs_path)

    # Clear remaining slots
    for i in range(len(files) + 1, MAX_SLOTS + 1):
        win.clearProperty(f"masterwork.pl.{i}.label")
        win.clearProperty(f"masterwork.pl.{i}.path")


if __name__ == "__main__":
    update_playlist_properties()
