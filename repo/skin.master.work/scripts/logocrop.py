# -*- coding: utf-8 -*-
"""MasterWork: clearlogo transparent-padding trimmer.

When a focused item's clearlogo is requested this module:
  1. Resolves local / special:// / image:// / http(s) URLs via xbmcvfs / urllib.
  2. Opens the image in PIL, computes the bounding-box of non-transparent pixels,
     adds a 2 px safety margin (clamped to image bounds) so anti-aliased edges
     never clip.
  3. Saves the cropped PNG (or the original if already tight) to a per-URL
     MD5 cache under *cropped_logos/*.
  4. Sets Window(Home).Property(masterwork.clearlogo.cropped) pointing to the
     cache file so the skin knows which pre-processed path to use.
  5. Runs in a lightweight daemon worker thread (deduplicated by logo URL)
     so Kodi UI navigation stays 60 fps smooth.
"""
import hashlib
import os
import queue
import threading
import time
import io
import urllib.parse
import urllib.request

import xbmc
import xbmcgui
import xbmcvfs

from PIL import Image

HOME = xbmcgui.Window(10000)

PROP = "masterwork.clearlogo.cropped"
PROP_FOR = "masterwork.clearlogo.for"

# --------------------------------------------------------------------------- cache
CACHE_DIR = xbmcvfs.translatePath(
    "special://profile/addon_data/skin.master.work/cropped_logos/"
)

# Trim cache to 300 files (LRU: oldest-modified first).
CACHE_MAX_FILES = 300

# Transparent safety margin (px) — clamped so we never crop outside original bounds.
SAFETY_MARGIN = 2

_cache_lock = threading.Lock()

# --------------------------------------------------------------------------- helpers


def _log(text):
    xbmc.log(f"[skin.masterwork-logocrop] {text}", xbmc.LOGDEBUG)


def _ensure_cache_dir():
    if not xbmcvfs.exists(CACHE_DIR):
        xbmcvfs.mkdirs(CACHE_DIR)


def _trim_cache():
    """Remove oldest-modified files until we are under CACHE_MAX_FILES."""
    _ensure_cache_dir()
    with _cache_lock:
        try:
            files = [
                os.path.join(CACHE_DIR, f)
                for f in xbmcvfs.listdir(CACHE_DIR)[1]
            ]
        except Exception:
            return
        if len(files) <= CACHE_MAX_FILES:
            return
        files.sort(key=os.path.getmtime)
        for f in files[: len(files) - CACHE_MAX_FILES]:
            try:
                xbmcvfs.delete(f)
            except Exception:
                pass


def _md5(text):
    return hashlib.md5(text.encode("utf-8", errors="replace")).hexdigest()[:12]


def _resolve_path(logo_url):
    """Return a path xbmcvfs.File can read.  Handles local, special://, image://."""
    if not logo_url or not logo_url.strip():
        return ""
    url = logo_url.strip()
    # image:// …/path/to/file.png → decode the bare path
    if url.startswith("image://"):
        url = urllib.parse.unquote(url[8:].rstrip("/"))
    # special:// … → translatePath
    if "special://" in url:
        url = xbmcvfs.translatePath(url)
    # plain local URL (http/https) stays as-is
    return url


def _open_image(path):
    """Open an image from *path* (local or http(s))."""
    if path.startswith(("http://", "https://")):
        f = urllib.request.urlopen(path, timeout=10)
        data = f.read()
        f.close()
        img = Image.open(io.BytesIO(data))
    else:
        vf = xbmcvfs.File(path, "r")
        data = vf.readBytes()
        vf.close()
        img = Image.open(io.BytesIO(data))
    return img


def _focused_logo():
    """Return the first non-empty clearlogo infoLabel found, or empty string."""
    checks = [
        "Container(591).ListItem.Art(clearlogo)",
        "Container(594).ListItem.Art(clearlogo)",
        "Container(595).ListItem.Art(clearlogo)",
        "Container.ListItem.Art(clearlogo)",
        "ListItem.Art(clearlogo)",
        "Container.ListItem.Art(tvshow.clearlogo)",
        "ListItem.Art(tvshow.clearlogo)",
    ]
    for label in checks:
        try:
            val = xbmc.getInfoLabel(label)
            if val and val.strip():
                return val.strip()
        except Exception:
            pass
    return ""


# --------------------------------------------------------------------------- worker


def _worker(q):
    while True:
        url, out_path = q.get()
        try:
            resolved = _resolve_path(url)
            if not resolved:
                continue
            img = _open_image(resolved)
            img = img.convert("RGBA")
            w, h = img.size

            # Compute bounding-box of non-transparent pixels.
            bbox = img.getbbox()

            if bbox is not None:
                x0, y0, x1, y1 = bbox
                # Add 2 px safety margin, clamped to original image bounds.
                x0 = max(x0 - SAFETY_MARGIN, 0)
                y0 = max(y0 - SAFETY_MARGIN, 0)
                x1 = min(x1 + SAFETY_MARGIN, w)
                y1 = min(y1 + SAFETY_MARGIN, h)

                cropped = img.crop((x0, y0, x1, y1))
            else:
                cropped = img

            # Ensure cache directory exists before writing.
            _ensure_cache_dir()
            # Atomic write: tmp → replace.
            tmp_path = out_path + ".tmp.png"
            cropped.save(tmp_path, "PNG")
            os.replace(tmp_path, out_path)

            _trim_cache()

            # Only set the property if the focused logo is still the same URL.
            if _focused_logo() == url:
                HOME.setProperty(PROP, out_path)
                HOME.setProperty(PROP_FOR, url)
        except Exception:
            _log(f"crop failed: {url}")
        finally:
            q.task_done()


# --------------------------------------------------------------------------- public API


class LogoCropJob:
    """Per-instance ticker that queues logo-crop tasks on a shared daemon thread."""

    def __init__(self):
        self._q = queue.Queue()
        t = threading.Thread(target=_worker, args=(self._q,), daemon=True)
        t.start()
        self.last_url = ""

    def tick(self):
        """Call every frame from the skin's OnFocus / OnTick handler.

        Returns True while active, False when the skin view exited (to allow
        the skin to clean up references).
        """
        # Only run during Home / Videos / MovieInformation views.
        if not (
            xbmc.getCondVisibility("Window.IsActive(home)")
            or xbmc.getCondVisibility("Window.IsActive(videos)")
            or xbmc.getCondVisibility("Window.IsActive(movieinformation)")
        ):
            if self.last_url:
                HOME.clearProperty(PROP)
                HOME.clearProperty(PROP_FOR)
                self.last_url = ""
            return False

        url = _focused_logo()

        if url != self.last_url:
            self.last_url = url

            # Clear stale property immediately.
            HOME.clearProperty(PROP)
            HOME.clearProperty(PROP_FOR)

            if url:
                out_path = os.path.join(CACHE_DIR, f"{_md5(url)}.png")
                if os.path.isfile(out_path):
                    # Already cached — use immediately (zero delay).
                    HOME.setProperty(PROP, out_path)
                    HOME.setProperty(PROP_FOR, url)
                else:
                    # Queue for async processing.
                    self._q.put((url, out_path))
            else:
                self.last_url = ""
                return False

        return True
