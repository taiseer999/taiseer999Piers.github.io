# -*- coding: utf-8 -*-
"""MasterWork: blur background pre-processor.

When a focused item's fanart is requested this module:
  1. Resolves local / special:// / image:// URLs via xbmcvfs.
  2. Opens the image in PIL, detects & trims baked-in black bars (luma < 16).
  3. Compares the true aspect ratio against screen AR.
  4. If bars were trimmed or AR mismatch > 0.08: downscales to 480 px wide,
     applies GaussianBlur(radius=28), saves to a cache JPEG.
  5. Sets Window(Home).Property(masterwork.blurbg.blur) and
     masterwork.blurbg.crop) so the skin knows which pre-processed path to use.
  6. Runs in a lightweight daemon worker thread (deduplicated by fanart_url)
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

from PIL import Image, ImageFilter

HOME = xbmcgui.Window(10000)


def _log(text):
    xbmc.log(f"[skin.masterwork-blurbg] {text}", xbmc.LOGDEBUG)


# --------------------------------------------------------------------------- cache
CACHE_DIR = xbmcvfs.translatePath(
    "special://profile/addon_data/skin.master.work/blur_cache/"
)

# Trim cache to 300 files (LRU: oldest-modified first).
CACHE_MAX_FILES = 300
CACHE_QUALITY_BLUR = 85
CACHE_QUALITY_CROP = 92
GAUSSIAN_RADIUS = 28
TARGET_WIDTH = 480
AR_TOLERANCE = 0.08
BLACK_LUMA_THRESHOLD = 16
EDGE_FRACTION = 0.30

_cache_lock = threading.Lock()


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


def _resolve_path(fanart_url):
    """Return a path xbmcvfs.File can read.  Handles local, special://, image://."""
    if not fanart_url or not fanart_url.strip():
        return ""
    url = fanart_url.strip()
    # image:// …/path/to/file.jpg → decode the bare path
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
        f = urllib.request.urlopen(path, timeout=15)
        data = f.read()
        f.close()
        img = Image.open(io.BytesIO(data))
    else:
        vf = xbmcvfs.File(path, "r")
        data = vf.readBytes()
        vf.close()
        img = Image.open(io.BytesIO(data))
    return img


def _detect_black_bars(img):
    """Return (cropped_image, was_cropped) where *was_cropped* is True if any bars removed.

    Scans inward row-by-row (top/bottom) and column-by-column (left/right) from each edge,
    counting consecutive dark rows/columns.  Only registers a bar when >= 6 px are found.
    """
    arr = img.convert("L").load()
    w, h = img.size
    if w == 0 or h == 0:
        return img, False

    top = 0
    bottom = h
    left = 0
    right = w

    max_edge_h = int(h * EDGE_FRACTION)
    max_edge_w = int(w * EDGE_FRACTION)

    # top: count consecutive dark rows from row 0
    count = 0
    r = 0
    while r < min(max_edge_h, h - 1):
        if all(arr[c, r] < BLACK_LUMA_THRESHOLD for c in range(w)):
            count += 1
        else:
            break
        r += 1
    top = count if count >= 6 else 0

    # bottom: count consecutive dark rows from row h-1 downward
    count = 0
    r = h - 1
    while r >= top + 6:
        if all(arr[c, r] < BLACK_LUMA_THRESHOLD for c in range(w)):
            count += 1
        else:
            break
        r -= 1
    bottom = h - count if count >= 6 else h

    # left: count consecutive dark columns from col 0
    count = 0
    c = 0
    while c < min(max_edge_w, w - 1):
        if all(arr[c, row] < BLACK_LUMA_THRESHOLD for row in range(h)):
            count += 1
        else:
            break
        c += 1
    left = count if count >= 6 else 0

    # right: count consecutive dark columns from col w-1 leftward
    count = 0
    c = w - 1
    while c >= left + 6:
        if all(arr[c, row] < BLACK_LUMA_THRESHOLD for row in range(h)):
            count += 1
        else:
            break
        c -= 1
    right = w - count if count >= 6 else w

    was_cropped = (top > 0 or bottom < h or left > 0 or right < w)
    if was_cropped:
        img = img.crop((left, top, right, bottom))
    return img, was_cropped


# --------------------------------------------------------------------------- worker

_work_queue = queue.Queue()
_worker_thread = None
_pending_urls = set()  # fanart_urls currently being processed
_latest_url = ""
_active_url = ""


def _worker():
    """Background daemon worker: resolves, crops, blurs, saves."""
    while True:
        fanart_url, callback = _work_queue.get()
        if fanart_url is None:
            _pending_urls.discard(None)
            break

        if fanart_url != _latest_url:
            _pending_urls.discard(fanart_url)
            _work_queue.task_done()
            continue

        _pending_urls.add(fanart_url)
        md5_tag = _md5(fanart_url)
        expected_crop = os.path.join(CACHE_DIR, f"{md5_tag}_crop.jpg")
        expected_blur = os.path.join(CACHE_DIR, f"{md5_tag}_blur.jpg")
        crop_path = expected_crop if os.path.isfile(expected_crop) and os.path.getsize(expected_crop) > 0 else ""
        blur_path = expected_blur if os.path.isfile(expected_blur) and os.path.getsize(expected_blur) > 0 else ""

        # Cache-hit detection: if cached blur (or crop+blur) already exists on disk, apply immediately
        if blur_path:
            _log(f"cache hit {fanart_url[:80]}")
            _run(callback, fanart_url, blur_path, crop_path, bool(crop_path))
            _work_queue.task_done()
            _pending_urls.discard(fanart_url)
            continue

        path = _resolve_path(fanart_url)
        if not path:
            _log(f"resolve failed {fanart_url[:80]}")
            _run(callback, fanart_url, "", "", False)
            _work_queue.task_done()
            _pending_urls.discard(fanart_url)
            continue

        try:
            img = _open_image(path)
            img = img.convert("RGB")
        except Exception:
            _log(f"open failed {fanart_url[:80]}")
            _run(callback, fanart_url, "", "", False)
            _work_queue.task_done()
            _pending_urls.discard(fanart_url)
            continue

        img, cropped = _detect_black_bars(img)
        cropped_w, cropped_h = img.size

        screen_w = int(xbmc.getInfoLabel("System.ScreenWidth") or "1920")
        screen_h = int(xbmc.getInfoLabel("System.ScreenHeight") or "1080")
        screen_ar = screen_w / max(1, screen_h)
        true_ar = cropped_w / max(1, cropped_h)

        needs_blur = abs(true_ar - screen_ar) > AR_TOLERANCE or cropped

        if cropped:
            img.save(expected_crop, "JPEG", quality=CACHE_QUALITY_CROP)
            crop_path = expected_crop
            _log(f"crop saved {crop_path}")

        if needs_blur:
            if cropped_w > TARGET_WIDTH:
                ratio = TARGET_WIDTH / cropped_w
                new_h = int(cropped_h * ratio)
                img = img.resize((TARGET_WIDTH, new_h), Image.LANCZOS)

            blurred = img.filter(ImageFilter.GaussianBlur(GAUSSIAN_RADIUS))
            blurred.save(expected_blur, "JPEG", quality=CACHE_QUALITY_BLUR)
            blur_path = expected_blur
            _log(f"blur saved {blur_path}")

        _trim_cache()
        _run(callback, fanart_url, blur_path, crop_path, cropped)
        _work_queue.task_done()
        _pending_urls.discard(fanart_url)


def _run(callback, fanart_url, blur_path, crop_path, cropped):
    if callback:
        try:
            callback(fanart_url, blur_path, crop_path)
        except Exception:
            pass


def _ensure_worker():
    global _worker_thread
    if _worker_thread is None or not _worker_thread.is_alive():
        _ensure_cache_dir()
        _worker_thread = threading.Thread(target=_worker, daemon=True, name="blurbg-worker")
        _worker_thread.start()


# --------------------------------------------------------------------------- public API

_blur_callbacks = {}  # fanart_url -> callback


def update(fanart_url):
    """Queue blur/background processing for *fanart_url* (immediately clearing stale art on change)."""
    global _latest_url, _active_url
    url = (fanart_url or "").strip()
    if not url:
        _latest_url = ""
        _active_url = ""
        clear_properties()
        return

    if url != _active_url:
        _active_url = url
        _latest_url = url
        # Immediately clear previous item's blurred/cropped backdrop so stale artwork never lingers
        # while the new item's artwork is resolved or when the new item doesn't need blur/crop!
        md5_tag = _md5(url)
        expected_crop = os.path.join(CACHE_DIR, f"{md5_tag}_crop.jpg")
        expected_blur = os.path.join(CACHE_DIR, f"{md5_tag}_blur.jpg")
        has_crop = os.path.isfile(expected_crop) and os.path.getsize(expected_crop) > 0
        has_blur = os.path.isfile(expected_blur) and os.path.getsize(expected_blur) > 0
        if has_blur:
            HOME.setProperty("masterwork.blurbg.blur", expected_blur)
            HOME.setProperty("masterwork.blurbg.crop", expected_crop if has_crop else "")
            return
        clear_properties()

    if url in _pending_urls:
        return

    def _callback(furl, blur_path, crop_path):
        if furl != _latest_url:
            return
        HOME.setProperty("masterwork.blurbg.blur", blur_path or "")
        HOME.setProperty("masterwork.blurbg.crop", crop_path or "")

    _ensure_worker()
    while not _work_queue.empty():
        try:
            old_item = _work_queue.get_nowait()
            if old_item[0] is None:
                _work_queue.put(old_item)
                break
            _pending_urls.discard(old_item[0])
            _work_queue.task_done()
        except Exception:  # noqa: BLE001
            break
    _work_queue.put((url, _callback))


def clear_properties():
    """Clear any cached blur/crop properties so Kodi falls back to raw fanart."""
    HOME.setProperty("masterwork.blurbg.blur", "")
    HOME.setProperty("masterwork.blurbg.crop", "")


# Shutdown helper (called by the service on exit).
def shutdown():
    global _latest_url, _active_url
    _latest_url = ""
    _active_url = ""
    _work_queue.put((None, None))
    global _worker_thread
    if _worker_thread:
        _worker_thread.join(timeout=5)
        _worker_thread = None
    _blur_callbacks.clear()
