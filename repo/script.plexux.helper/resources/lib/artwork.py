"""Title logos without their empty border and blurred backgrounds, made ahead of time and kept.

TMDb Helper makes both while a title is focused: the logo was first shown as it is and then jumped to its place, the
background came late, again on every visit. Here every title of a home row gets its pictures before the row is written
(see widgets.py), so the skin has them with the first frame. The work is done by a small program (native/art); where it
does not run, nothing is made and TMDb Helper's pictures are shown as before.
"""
import hashlib
import os
import subprocess
import threading
import time
import urllib.parse

import xbmc
import xbmcvfs

from resources.lib.actions import log

FOLDER = 'special://temp/plexux/'     # Kodi shows pictures from temp directly, without a copy in its texture cache
PROGRAM = f'special://home/addons/script.plexux.helper/resources/bin/{os.uname().machine}/plexux-art'
TILED = '-tiled.jpg'                  # next to every blur: what Arctic Fuse's background shows
LOGO, BLUR = 'logo', 'blur'
ENDING = {LOGO: '.png', BLUR: '.jpg'}
RETRY = 24 * 3600                     # a picture that could not be made is tried again after a day
KEEP = 6000                           # files
_folder = ''


def folder():
    global _folder
    if not _folder:
        _folder = xbmcvfs.translatePath(FOLDER)
        os.makedirs(_folder, exist_ok=True)
    return _folder


def path(kind, url):
    return folder() + hashlib.md5(url.encode()).hexdigest() + ENDING[kind]


def ready(kind, url):
    """The finished picture for this artwork, or ''."""
    if not url:
        return ''
    target = path(kind, url)
    try:
        return target if os.stat(target).st_size else ''
    except OSError:
        return ''


def missing(kind, url):
    if not url:
        return False
    try:
        found = os.stat(path(kind, url))
        return not found.st_size and time.time() - found.st_mtime > RETRY
    except OSError:
        return True


def make(jobs):
    """Make what is missing of [(kind, artwork url)]. Returns the number of new pictures."""
    jobs = [job for job in dict.fromkeys(jobs) if missing(*job)]
    program = xbmcvfs.translatePath(PROGRAM)
    if not jobs or not os.path.exists(program):
        return 0
    done, started = 0, time.monotonic()
    if not os.access(program, os.X_OK):           # installed from a zip: Kodi drops the permission
        os.chmod(program, 0o755)
    source, monitor = f'{folder()}source{threading.get_ident()}', xbmc.Monitor()
    worker = subprocess.Popen([program], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    try:
        for kind, url in jobs:
            if monitor.abortRequested():
                break
            target, answer = path(kind, url), 'no picture'
            # Kodi's copy of the picture (it is loaded from the server and kept if there is none yet)
            if xbmcvfs.copy(f"image://{urllib.parse.quote(url, safe='')}/", source):
                worker.stdin.write(f'{kind}\t{source}\t{target}\n')
                answer = worker.stdout.readline().strip()
            if answer == 'ok':
                done += 1
            else:
                log(f'{kind} not made: {answer or "program ended"}', xbmc.LOGWARNING)
                with open(target, 'wb'):
                    pass
    finally:
        worker.stdin.close()
        worker.stdout.close()
        worker.wait(5)
        if os.path.exists(source):
            os.remove(source)
    log(f'{done} of {len(jobs)} pictures made in {(time.monotonic() - started) * 1000:.0f} ms')
    return done


def tidy():
    """Forget the oldest pictures when there are far more than the rows need (they are simply made again)."""
    files = [entry for entry in os.scandir(folder()) if entry.is_file()]
    if len(files) > KEEP:
        for entry in sorted(files, key=lambda e: e.stat().st_mtime)[:len(files) - KEEP // 2]:
            os.remove(entry.path)
