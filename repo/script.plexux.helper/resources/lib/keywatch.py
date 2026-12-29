"""No key repeat for the Ugoos UR02 Bluetooth remote: every press is exactly one step. Only OK may be held where that
opens the menu (keymap: longpress).

Its keys arrive through a Bluetooth input device (it appears when the remote connects; Amlogic's input_btrcu
carries the power key), which reports only press and release (no kernel key repeat). Kodi repeats a held key
with its own timer (first repeat after 400 ms) until the release arrives - a long press sent dozens of
seek/scroll steps, and when a release got lost on the Bluetooth link Kodi repeated the key forever. This thread reads the same events and injects the release itself shortly after every press, before
Kodi's first repeat: the kernel and Kodi (libinput) see a normal short press, and the remote's own late release
is dropped by the kernel because the key is already up.
"""
import os
import select
import struct
import time

import xbmc
import xbmcgui

from resources.lib.actions import WIDGET_WINDOWS, WINDOW_VIDEOS

DEVICES = ('input_btrcu',)
BUS_BLUETOOTH = '0005'
RESCAN = 3.0              # the remote's device comes and goes with its Bluetooth connection
RELEASE_AFTER = 0.15      # seconds after a press; Kodi repeats after 0.4 s
OK_KEYS = {28, 96, 352, 353}      # KEY_ENTER, KEY_KPENTER, KEY_OK, KEY_SELECT
HOLD_MAX = 1.0            # a held OK; Kodi opens the menu after 0.4 s. Later the release got lost
NO_DIALOG = 9999
EVENT = struct.Struct('llHHi')
EV_SYN, EV_KEY = 0, 1


def log(msg, level=xbmc.LOGINFO):
    xbmc.log(f'[plexux] keywatch: {msg}', level)


def device_paths():
    """Event nodes of Bluetooth remotes (bus 0005) and of Amlogic's Bluetooth remote device."""
    paths = []
    for name in os.listdir('/sys/class/input'):
        if not name.startswith('event'):
            continue
        base = f'/sys/class/input/{name}/device/'
        try:
            with open(base + 'name') as f:
                dev_name = f.read().strip()
            with open(base + 'id/bustype') as f:
                bus = f.read().strip()
        except OSError:
            continue
        if dev_name in DEVICES or bus == BUS_BLUETOOTH:
            paths.append('/dev/input/' + name)
    return paths


def may_hold(code):
    """OK in a window with a longpress in keymap/plexux.xml. Elsewhere Kodi would repeat it."""
    if code not in OK_KEYS:
        return False
    dialog = xbmcgui.getCurrentWindowDialogId()
    if dialog != NO_DIALOG:
        return 13000 <= dialog < 13008
    return xbmcgui.getCurrentWindowId() in WIDGET_WINDOWS | {WINDOW_VIDEOS}


def release(fd, code):
    now = time.time()
    sec, usec = int(now), int((now % 1) * 1e6)
    os.write(fd, EVENT.pack(sec, usec, EV_KEY, code, 0) + EVENT.pack(sec, usec, EV_SYN, 0, 0))


def watch_forever():
    if not os.path.isdir('/sys/class/input'):       # Linux only (macOS, Windows, tvOS have no such devices)
        return
    mon = xbmc.Monitor()
    fds, down = {}, {}          # down: (fd, code) -> time the release is due
    next_scan = 0.0
    while not mon.abortRequested():
        if time.monotonic() >= next_scan:
            next_scan = time.monotonic() + RESCAN
            for path in set(device_paths()) - set(fds.values()):
                try:
                    fds[os.open(path, os.O_RDWR | os.O_NONBLOCK)] = path
                    log(f'watching {path}')
                except OSError as exc:
                    log(f'{path}: {exc!r}', xbmc.LOGWARNING)
        if not fds:
            mon.waitForAbort(RESCAN)
            continue
        now = time.monotonic()
        timeout = min([due - now for due in down.values()] + [next_scan - now])
        ready, _, _ = select.select(list(fds), [], [], max(timeout, 0))
        for fd in ready:
            try:
                data = os.read(fd, EVENT.size * 64)
            except OSError as exc:        # device gone (e.g. Bluetooth reconnect): reopen later
                log(f'{fds[fd]}: {exc!r}', xbmc.LOGWARNING)
                os.close(fd)
                del fds[fd]
                continue
            for i in range(0, len(data) - EVENT.size + 1, EVENT.size):
                _, _, typ, code, value = EVENT.unpack_from(data, i)
                if typ != EV_KEY:
                    continue
                if value == 1:
                    pressed = time.monotonic()
                    down[(fd, code)] = pressed + (HOLD_MAX if may_hold(code) else RELEASE_AFTER)
                elif value == 0:
                    down.pop((fd, code), None)
        now = time.monotonic()
        for (fd, code), due in list(down.items()):
            if fd not in fds:
                down.pop((fd, code))
            elif now >= due:
                down.pop((fd, code))
                try:
                    release(fd, code)
                except OSError as exc:
                    log(f'release failed: {exc!r}', xbmc.LOGWARNING)
    for fd in fds:
        os.close(fd)
